"""Ambil data UI Coretax secara read-only melalui akses yang diizinkan.

Modul ini tidak memasukkan password, mengambil token, atau menjalankan aksi
penulisan. Login desktop ditangani terpisah oleh spt_desktop.auth.

Exception-handling policy for this module:
- Capture code may interact with a remote, obfuscated, single-page application.
  Transient DOM/CDP failures are therefore common. Broad exception containment
  is used deliberately when the only safe fallback is to degrade a capture and
  record a diagnostic event.
- Every `except` block must be justified in a comment: cleanup, diagnostics, or
  an explicit graceful-degradation contract. Never swallow exceptions that can
  hide auth, privacy, provenance or stop-signal failures.
- Capture diagnostics use `error=exc` only through the existing closed type/frame
  sanitizer, which never reads exception text, args, locals or payloads.
"""
from coretax_contract_literals import TABLE_CAPTURE_BUDGET_WARNING, TAXPAYER_AGGREGATE_FIELD

from spt_desktop import diagnostics
from spt_desktop import owned_process_cpu
import time
import random
_diagnostic_clock = time.perf_counter
import re
import json
import os
import sys
from contextlib import ExitStack, contextmanager, nullcontext
from contextvars import ContextVar
from hashlib import sha256
from uuid import uuid4
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlparse
from coretax_exporter import in_scope, validate_scope, deduplicate_inventory
from coretax_json import (JsonSafetyError, LOOKUP_HEADERS, SUBMITTED_ENDPOINT,
                          adapt_inventory_page, read_inventory_page, validate_detail_source,
                          validate_inventory_rows)
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import Error as PlaywrightError
from coretax_portal_request import (CORETAX_BROWSER_REQUEST, CORETAX_BROWSER_REQUEST_BATCH,
                                    CORETAX_ORIGIN as ORIGIN, CORETAX_SESSION_PREFIX,
                                    DEFAULT_TRANSPORT_LIMITS, _dgt_code_matches,
                                    dispose_owned_document, rate_limit_acquire, rate_limit_enabled,
                                    send_with_retry,
                                    trusted_origin as _portal_trusted_origin)
from coretax_corporate import CIT_SOURCE_SHA256
from coretax_inventory import (DIRECT_BASELINE_MAX_BYTES, InventoryFilterRoute, cached_year_filters,
                               compare_direct_pagination, matched_inventory_baseline, plan_year_filters,
                               plan_year_filters_cached, read_direct_baseline, read_period_catalog,
                               validate_partition_response, prove_period_equivalence)
import coretax_run_json

CELL_JS = r'''(cell) => {
 // Each large-page read previously deep-cloned every cell and mutated the
 // clones. Traverse the original text nodes without any DOM writes; exclude
 // precisely the same descendants (but not the cell itself) as the clone.
 const ignored='.p-column-title,button,script,style,.p-hidden-accessible,input,textarea,select';
 const walker=cell.ownerDocument.createTreeWalker(cell,NodeFilter.SHOW_TEXT);
 const fragments=[];
 for(let node=walker.nextNode();node;node=walker.nextNode()){
   const matched=node.parentElement?.closest(ignored);
   if(!matched || matched===cell || !cell.contains(matched))
     fragments.push(node.nodeValue||'');
 }
 let text=fragments.join('').replace(/\s+/g,' ').trim();
 const vals=[...cell.querySelectorAll('input:not([type=password]):not([type=hidden]),textarea,select')]
 .filter(e=>e.getAttribute('role')!=='combobox' && !e.closest('.p-hidden-accessible') && (!(e.type==='radio'||e.type==='checkbox')||e.checked))
 .map(e=>(e.type==='checkbox'||e.type==='radio') ? String(e.checked) : (e.tagName==='SELECT' ? e.selectedOptions[0]?.textContent||e.value : e.value));
 return [text,...vals.filter(v=>v!=='' && v!==text)].filter(Boolean).join(' | ');
}'''

GROUP_JS = r'''(element) => {
 const visible=e=>!!e.getClientRects().length;
 const headings='h1,h2,h3,h4,h5,h6,[role="heading"],legend,.p-accordion-header-text,.p-panel-title';
 // Stop at another table: its heading cannot label this table/group.
 for(let current=element;current && !current.matches('.p-tabview-panel');current=current.parentElement){
  for(let sibling=current.previousElementSibling;sibling;sibling=sibling.previousElementSibling){
   if(sibling.matches('table')||sibling.querySelector('table')) break;
   const found=[...(sibling.matches(headings)?[sibling]:[]),...sibling.querySelectorAll(headings)].filter(visible);
   if(found.length===1) return (found[0].innerText||'').trim();
   if(found.length>1) return '';
  }
  if(current.matches('section,fieldset')) break;
 }
 return '';
}'''

CORPORATE_STRUCTURE_JS = r'''(table, name) => {
 const panel=table.closest('.p-tabview-panel');
 const form=table.closest('rshshr-citr-l1a-form,rshshr-citr-l1d-form,rshshr-citr-l2-form,rshshr-citr-l9-form,rshshr-citr-l3-form,rshshr-citr-l11a-form,rshshr-citr-l11b-form');
 if(!panel || !form || form.closest('.p-tabview-panel')!==panel) return null;
 const expectedForm=name==='L1-A'?'rshshr-citr-l1a-form':name==='L1-D'?'rshshr-citr-l1d-form':name==='L2'?'rshshr-citr-l2-form':name==='L9'?'rshshr-citr-l9-form':name==='L3'?'rshshr-citr-l3-form':name==='L11-A'?'rshshr-citr-l11a-form':name==='L11-B'?'rshshr-citr-l11b-form':'';
 if(form.localName!==expectedForm) return null;
 const roles={
  'rsh-citr-l1a-grid1':['L1-A','A. LAPORAN LABA RUGI'],
  'rsh-citr-l1a-grid2':['L1-A','B. LAPORAN POSISI KEUANGAN'],
  'rsh-citr-l1a-grid3':['L1-A','B. LAPORAN POSISI KEUANGAN'],
  'rsh-citr-l1d-grid1':['L1-D','A. LAPORAN LABA RUGI'],
  'rsh-citr-l1d-grid2':['L1-D','B. LAPORAN POSISI KEUANGAN'],
  'rsh-citr-l1d-grid3':['L1-D','B. LAPORAN POSISI KEUANGAN'],
  'rsh-citr-l2-form-grid1':['L2','A. DAFTAR PEMEGANG SAHAM/PEMILIK MODAL DAN JUMLAH DIVIDEN/PEMBAGIAN LABA YANG DIBAGIKAN SERTA DAFTAR SUSUNAN PENGURUS DAN KOMISARIS'],
  'rsh-citr-l2-form-grid2':['L2','B. DAFTAR PENYERTAAN MODAL, UTANG, DAN/ATAU PIUTANG PADA PERUSAHAAN AFILIASI'],
  'rsh-citr-l3-grid1':['L3','A. PENGHASILAN DARI LUAR NEGERI'],
  'rshshr-citr-l3-grid2':['L3','B. PPh YANG DIPOTONG/DIPUNGUT PIHAK LAIN'],
  'rshshr-citr-l11a-grid1':['L11-A','I. DAFTAR NOMINATIF BIAYA PROMOSI DAN PENJUALAN, SERTA PENGGANTIAN ATAU IMBALAN DALAM BENTUK NATURA DAN/ATAU KENIKMATAN'],
  'rshshr-citr-l11a-grid2':['L11-A','II. DAFTAR NOMINATIF BIAYA ENTERTAINMENT'],
  'rshshr-citr-l11a-grid3':['L11-A','III. DAFTAR PIUTANG YANG NYATA-NYATA TIDAK DAPAT DITAGIH'],
  'rsh-citr-l11a-grid4':['L11-A','IV. RINCIAN BAGI WAJIB PAJAK PEMBERI NATURA DAN/ATAU KENIKMATAN'],
  'rshshr-citr-l11a-grid5':['L11-A','V. DAFTAR DEBITUR NON-PERFORMING LOAN'],
  'rsh-citr-l11b-form-grid1':['L11-B','II. PERBANDINGAN ANTARA UTANG DAN MODAL (DEBT TO EQUITY RATIO)'],
  'rsh-citr-l11b-form-grid2':['L11-B','II. PERBANDINGAN ANTARA UTANG DAN MODAL (DEBT TO EQUITY RATIO)'],
  'rsh-citr-l11b-form-grid3':['L11-B','III. PENGHITUNGAN BIAYA PINJAMAN'],
  'rshshr-citr-l9-form-grid1':['L9','HARTA BERWUJUD'],
  'rshshr-citr-l9-form-grid2':['L9','BANGUNAN'],
  'rshshr-citr-l9-form-grid3':['L9','HARTA TIDAK BERWUJUD']
 };
 const components=[],groups=[];
 for(let node=table.parentElement;node && node!==form;node=node.parentElement){
  if(roles[node.localName]) components.push(node.localName);
  if(!['p-panel','p-accordiontab'].includes(node.localName)) continue;
  let selector=node.localName==='p-panel'?'.p-panel-title':'.p-accordion-header-text';
  let headings=[...node.querySelectorAll(selector)].filter(e=>e.closest(node.localName)===node);
  if(!headings.length && node.localName==='p-accordiontab')
   headings=[...node.querySelectorAll('.p-accordion-header a')].filter(e=>e.closest('p-accordiontab')===node);
  if(headings.length!==1) return null;
  groups.unshift((headings[0].textContent||'').replace(/\s+/g,' ').trim());
 }
 if(components.length!==1) return null;
 const component=components[0], role=roles[component];
 if(role[0]!==name || groups[0]!==role[1]) return null;
 if(['L1-A','L1-D','L2','L3'].includes(name) && groups.length!==1) return null;
 if(name==='L11-A' && (component==='rsh-citr-l11a-grid4'?
    groups.length!==2 || groups[1]!=='IV.A DAFTAR SARANA DAN FASILITAS SERTA PENYUSUTANNYA':groups.length!==1)) return null;
 if(name==='L11-B' && (component==='rsh-citr-l11b-form-grid3'?groups.length!==1:
    groups.length!==2 || groups[1]!== (component==='rsh-citr-l11b-form-grid1'?
    'A. PENGHITUNGAN RATA-RATA SALDO UTANG':'B. PENGHITUNGAN SALDO RATA-RATA MODAL'))) return null;
 if(name==='L9'){
  const inner=component.endsWith('grid2')?['PERMANEN','TIDAK PERMANEN']:
   ['KELOMPOK 1','KELOMPOK 2','KELOMPOK 3','KELOMPOK 4','LAINNYA','KELOMPOK LAINNYA'];
  if(groups.length!==2 || !inner.includes(groups[1])) return null;
 }
 return {form:name,component,groups};
}'''


TABLE_JS = r'''(table) => {
 const value=CELL;
 const group=GROUP;
 const hrows=table.tHead ? [...table.tHead.rows].filter(r=>![...r.cells].some(c=>c.querySelector('p-columnfilter,input,select'))) : [];
 const matrix=[];
 hrows.forEach((tr,ri)=>{
  matrix[ri] ||= []; let ci=0;
  [...tr.cells].forEach(c=>{
   while(matrix[ri][ci]!==undefined)ci++;
   for(let r=ri;r<ri+(c.rowSpan||1);r++){
    matrix[r] ||= [];
    for(let x=ci;x<ci+(c.colSpan||1);x++)matrix[r][x]=value(c);
   }
   ci+=c.colSpan||1;
  });
 });
 const width=Math.max(0,...matrix.map(r=>r.length));
 const headers=Array.from({length:width},(_,i)=>[...new Set(matrix.map(r=>r[i]).filter(Boolean))].join(' / ')||`Kolom ${i+1}`);
 const bodyRows=[...table.tBodies].flatMap(b=>[...b.rows]).filter(r=>!r.classList.contains('p-datatable-emptymessage'))
 .filter(r=>!(r.cells.length===1 && r.cells[0].colSpan>1 && /tidak ada data|no records|no data/i.test(r.textContent)));
 const rows=bodyRows.map(r=>[...r.cells].map(value));
 const foot=table.tFoot ? [...table.tFoot.rows].map(r=>[...r.cells].map(value)) : [];
 const footer_spans=table.tFoot ? [...table.tFoot.rows].map(r=>[...r.cells].map(c=>c.colSpan||1)) : [];
 const caption=table.caption && table.caption.getClientRects().length ? table.caption.innerText.trim() : '';
 const result={headers,rows,footer:foot,footer_spans,group:caption||group(table)};
 const panel=table.closest('.p-tabview-panel'), form=table.closest('rshshr-citr-l8-form');
 const grid=table.closest('rsh-citr-l8-form-grid1');
 if(panel && form && grid && form.closest('.p-tabview-panel')===panel &&
    grid.closest('rshshr-citr-l8-form')===form &&
    panel.querySelectorAll('rshshr-citr-l8-form').length===1 &&
    form.querySelectorAll('rsh-citr-l8-form-grid1').length===1 &&
    form.querySelectorAll('table').length===1){
   // Raw cells and their positions come from the same owned-table snapshot.
   result.source_structure={form:'L8',component:'rsh-citr-l8-form-grid1',groups:[result.group]};
   result.body_spans=bodyRows.map(r=>[...r.cells].map(c=>c.colSpan));
   result.body_rowspans=bodyRows.map(r=>[...r.cells].map(c=>c.rowSpan));
 }
 return result;
}'''.replace('CELL', CELL_JS).replace('GROUP', GROUP_JS)

FIELDS_JS = r'''(root) => {
 const group=GROUP;
 const owner=root.closest('.p-tabview-panel');
 const visible=e=>!!e.getClientRects().length;
 const fields=[];
 const labelFor=e=>{
  let explicit=e.id ? root.querySelector('label[for="'+CSS.escape(e.id)+'"]') : null;
  if(explicit)return explicit.textContent.trim();
  let node=e;
  for(let n=0;n<7&&node&&node!==root;n++,node=node.parentElement){
   const labels=[...node.querySelectorAll('label')].filter(l=>visible(l));
   if(labels.length)return labels.map(l=>l.innerText.trim()).filter(Boolean).join(' / ');
  }
  return e.getAttribute('aria-label')||e.getAttribute('formcontrolname')||e.name||e.id||'Unnamed field';
 };
 const gridColumn=e=>{
  if(!e.closest('p-inputnumber'))return '';
  const cell=e.closest('.col-md-3');
  if(!cell || !cell.parentElement.matches('.row'))return '';
  const grid=cell.parentElement, columns=[...grid.children];
  if(columns.length!==4 || !columns.every(c=>c.matches('.col-md-3')&&visible(c)))return '';
  const amount=grid.parentElement, row=amount.parentElement;
  if(!amount.matches('.col-md-5') || !row.matches('.row') || !row.parentElement.matches('.p-accordion-content'))return '';
  // Match the explicit, same-container Bootstrap header grid, not the order
  // of populated inputs: omitted amount cells must retain their column.
  for(let prior=row.previousElementSibling;prior;prior=prior.previousElementSibling){
   if(!prior.matches('.row') || !visible(prior))continue;
   const header=prior.querySelector(':scope > .col-md-5 > .row');
   if(!header || header.querySelector('input,textarea,select'))continue;
   const cells=[...header.children];
   if(cells.length!==4 || !cells.every(c=>c.matches('.col-md-3')&&visible(c)))continue;
   const labels=cells.map(c=>(c.innerText||'').trim());
   if(labels.some(Boolean))return labels[columns.indexOf(cell)];
  }
  return '';
 };
 const context=e=>{
  const label=labelFor(e);
  const labels=[...e.parentElement.querySelectorAll(':scope > label')]
   .filter(l=>visible(l)&&l.innerText.trim()!==label&&!l.htmlFor);
  const result={};
  const heading=group(e);
  if(heading)result.group=heading;
  if(labels.length===1)result.column_label=labels[0].innerText.trim();
  else if(!labels.length){
   const column=gridColumn(e);
   if(column)result.column_label=column;
  }
  return result;
 };
 // Paginator inputs are navigation state, not business fields. Keep unnamed
 // inputs elsewhere: their value alone never proves a paginator origin.
 const include=e=>e.closest('.p-tabview-panel')===owner && !e.closest('table,.p-paginator') && !e.closest('[hidden],[aria-hidden="true"]');
 [...root.querySelectorAll('input:not([type=password]):not([type=hidden]),textarea,select')].filter(include).forEach(e=>{
  if(e.getAttribute('role')==='combobox')return;
  if(e.type==='radio'||e.type==='checkbox'){
   const control=e.closest('p-radiobutton,p-checkbox')||e;
   if(!visible(control))return;
   if(e.type==='radio'&&!e.checked&&e.getAttribute('aria-checked')!=='true')return;
   // PrimeNG may keep the AskedTo binding on the wrapper, not its input.
   const askedTo=e.type==='radio'&&control.getAttribute('formcontrolname')==='AskedTo';
   const field=e.name||e.getAttribute('formcontrolname')||(askedTo?'AskedTo':e.id);
   fields.push({...context(e),label:labelFor(e),field,value:e.type==='checkbox'?String(e.checked):e.value});
  }else if(visible(e))fields.push({...context(e),label:labelFor(e),field:e.getAttribute('formcontrolname')||e.name||e.id,value:e.tagName==='SELECT'?[...e.selectedOptions].map(o=>o.textContent).join(', '):e.value});
 });
 [...root.querySelectorAll('p-dropdown,p-multiselect')].filter(include).filter(visible).forEach(e=>{
  fields.push({...context(e),label:labelFor(e),field:e.getAttribute('formcontrolname')||e.id,value:e.querySelector('.p-dropdown-label,.p-multiselect-label')?.textContent.trim()||''});
 });
 return fields;
}'''.replace('GROUP', GROUP_JS)

# One synchronous read returns the panel's fields, text and document route.
# A return that switches mid-extraction cannot combine A's route with B's
# content, because the caller validates the href returned with the values.
PANEL_FIELDS_TEXT_JS = ('(root) => ({fields:(' + FIELDS_JS + ')(root),'
                        ' text:root.innerText, href:document.location.href})')

# Change detection only, not captured data: textContent avoids forced layout
# on every 500-row pagination poll. Full row sequence remains compared; an
# unobserved change fails closed under the existing state-poll deadline.
STATE_JS = "(e)=>JSON.stringify({p:[...e.querySelectorAll('.p-paginator-page.p-highlight')].map(x=>x.textContent.trim()),rows:[...e.querySelectorAll('tbody tr')].map(x=>x.textContent)})"

# Cursor state comparison stays bound to the pinned table rows; page markers
# remain on the owner because PrimeNG renders pagination beside the table.
TABLE_STATE_JS = r'''(owner, table) => JSON.stringify({
 p:[...owner.querySelectorAll('.p-paginator-page.p-highlight')].map(x=>x.textContent.trim()),
 rows:[...(table||owner).querySelectorAll('tbody tr')].map(x=>x.textContent)
})'''

# One owner-bound query returns the *original control*, not a boolean that
# requires a second round-trip to resolve an ElementHandle when it exists.
# A returned handle is used only by the existing click guard and is disposed
# after the attempt. Missing Previous yields a JSHandle(null), never a guessed
# replacement or a document-wide search.
OWNED_PREVIOUS_CONTROL_JS = r'''(owner, selector) => {
 if(!owner.isConnected || owner.ownerDocument!==document)
   throw new Error('Original paginator owner changed');
 return owner.querySelector(selector);
}'''

# The final post-loop limit check needs only presence, not a button handle.
# Keep its independent check (including after max_pages iterations), on the
# same owner with the exact original enabled selector.
OWNED_PREVIOUS_PRESENT_JS = r'''(owner, selector) => {
 if(!owner.isConnected || owner.ownerDocument!==document)
   throw new Error('Original paginator owner changed');
 return owner.querySelector(selector)!==null;
}'''

# Large-table pilot page-size guard: read the displayed label on the
# original paginator owner in a single read-only Playwright evaluation,
# without creating an ElementHandle that needs a second remote inner_text
# RPC. The original ASCII decimal and caller size cap remain in Python.
# Refuse a detached or replaced owner; no document-wide fallback.
OWNED_PILOT_LABEL_TEXT_JS = r'''owner => {
 const started=performance.now();
 if(!owner.isConnected || owner.ownerDocument!==document)
   throw new Error('Original paginator owner changed');
 const label=owner.querySelector('.p-paginator-rpp-options .p-dropdown-label');
 // Same held owner, same exact enabled-First selector as the next Python
 // query. A negative result is a pilot proof, never a click permission.
 const firstAbsence=owner.querySelector(
   '.p-paginator-first:not([disabled]):not(.p-disabled)')===null;
 return {text:label ? label.innerText : '', present:label!==null,
         first_absent:firstAbsence, renderer_ms:performance.now()-started};
}'''

# A pinned detail grid may share its paginator owner with a static sibling
# table, but any sibling alongside active pagination controls makes the
# paginator, progress and total ambiguous. Fail closed instead of certifying
# the pinned table from owner-wide state.
PINNED_AMBIGUOUS_PAGINATION_JS = r'''(owner, table) => {
 const sibling=[...owner.querySelectorAll('table')].some(candidate =>
   candidate!==table && candidate.isConnected &&
   (candidate.closest('p-table')||candidate.closest('.p-datatable')||
    candidate.parentElement)===owner);
 if(!sibling) return false;
 return owner.querySelector(
   '.p-paginator-next,.p-paginator-prev,.p-paginator-first,.p-paginator-current,'+
   '.p-paginator-rpp-options .p-dropdown-label')!==null;
}'''


# Only the no-First 500-row pilot path may reuse its observed negative lookup.
# Recheck the same enabled First selector, held owner and admitted label
# atomically with the original initial TABLE_JS read; a newly enabled First
# fails closed rather than skipping a required reset. No new browser RPC.
TABLE_PILOT_INITIAL_JS = r'''(table, {owner, selected, expected_href}) => {
 const nearest=table.closest('p-table')||table.closest('.p-datatable')||table.parentElement;
 if(!owner.isConnected || owner.ownerDocument!==document ||
    !table.isConnected || nearest!==owner)
   throw new Error('Inspected paginator owner changed before initial snapshot');
 if((PINNED_AMBIGUOUS)(owner, table))
   throw new Error('Ambiguous pagination ownership before initial snapshot');
 if(expected_href && document.location.href!==expected_href)
   throw new Error('Detail route changed before initial snapshot');
 if(owner.querySelector('.p-paginator-first:not([disabled]):not(.p-disabled)'))
   throw new Error('First-page pilot proof changed before initial snapshot');
 const label=owner.querySelector('.p-paginator-rpp-options .p-dropdown-label');
 if(!label || label.innerText.trim()!==selected)
   throw new Error('Pilot page size changed before initial snapshot');
 return {data:(CAPTURE_TABLE)(table), href:document.location.href};
}'''.replace('PINNED_AMBIGUOUS', PINNED_AMBIGUOUS_PAGINATION_JS).replace('CAPTURE_TABLE', TABLE_JS)


# A pinned detail read that keeps the owner also pins the page-size cap. The
# owner-bound label is revalidated atomically with the initial snapshot, so a
# First/Previous reset cannot silently redraw page 1 at a larger size. A
# table with no size label has no picker: enforce_cap already proved there is
# no oversized selection to retain, and a static table keeps its server
# default. A previously observed picker that disappears or reappears oversized
# fails closed.
TABLE_PINNED_INITIAL_JS = r'''(table, {owner, cap, require_picker, expected_href}) => {
 const nearest=table.closest('p-table')||table.closest('.p-datatable')||table.parentElement;
 if(!owner.isConnected || owner.ownerDocument!==document ||
    !table.isConnected || nearest!==owner)
   throw new Error('Inspected paginator owner changed before initial snapshot');
 if((PINNED_AMBIGUOUS)(owner, table))
   throw new Error('Ambiguous pagination ownership before initial snapshot');
 if(expected_href && document.location.href!==expected_href)
   throw new Error('Detail route changed before initial snapshot');
 const label=owner.querySelector('.p-paginator-rpp-options .p-dropdown-label');
 if(require_picker && !label)
   throw new Error('Pinned page size picker disappeared before initial snapshot');
 if(label){
   const text=label.innerText.trim();
   if(!text || !/^[0-9]+$/.test(text) || Number(text)>cap)
     throw new Error('Pinned page size exceeds caller cap before initial snapshot');
 }
 return {data:(CAPTURE_TABLE)(table), href:document.location.href};
}'''.replace('PINNED_AMBIGUOUS', PINNED_AMBIGUOUS_PAGINATION_JS).replace('CAPTURE_TABLE', TABLE_JS)


# Diagnostic-only: one read-only selector check on the ORIGINAL held owner.
# performance.now() covers only renderer execution after the RPC begins.
# The Python call duration minus this value is an inclusive residual: Playwright
# scheduling, IPC/transport, queueing and serialization, not proven queue time.
# No body rows, captions, HTML, control handles or request data leave the page.
DOM_RPC_TIMING_JS = r'''(owner, selector) => {
 const started=performance.now();
 if(!owner.isConnected || owner.ownerDocument!==document)
   return {status:'detached', renderer_ms:performance.now()-started};
 const present=owner.querySelector(selector)!==null;
 return {status:present?'present':'absent', renderer_ms:performance.now()-started};
}'''
# Observed positive-path/absent-control calls reached 108.80s on the
# pre-PR main baseline (12 Nov); 120s includes ~11s headroom. A stricter
# 150s guard for the late final check protects time for subsequent capture.
# These guards reduce risk but cannot time out an already queued sync RPC.
DOM_RPC_DIAGNOSTIC_MIN_REMAINING_SECONDS = {
    'before_previous_lookup': 120,
    'before_previous_limit_lookup': 150,
}

PAGINATOR_CLICK_JS = r'''(e, owner, deadline) => {
 const actual = e.closest('p-table') || e.closest('.p-datatable') || e.parentElement;
 const style = getComputedStyle(e);
 if (!e.isConnected || actual !== owner || !e.matches(
     '.p-paginator-first,.p-paginator-prev,.p-paginator-next') ||
     e.matches(':disabled,[disabled],.p-disabled') ||
     e.closest('[aria-disabled="true"]') || !e.getClientRects().length ||
     style.visibility === 'hidden' || style.visibility === 'collapse') return false;
 if(deadline!==undefined && performance.now()>=deadline) return false;
 e.click();
 return true;
}'''

# Inspect only paginator controls and a non-business page marker inside the
# original owned p-table. One remote evaluation replaces repeated locator
# count/state/handle lookups per page. Refuse nested/foreign ownership and
# never look for a replacement owner in the Document.
NATIVE_PAGINATOR_INSPECT_JS = r'''(owner, selector) => {
 if (!owner.isConnected || owner.ownerDocument!==document) return {status:'invalid'};
 const markers=owner.querySelectorAll('.p-paginator-current');
 if(markers.length!==1 || markers[0].closest('p-table')!==owner)
   return {status:'invalid'};
 const controls=owner.querySelectorAll(selector);
 if(controls.length>1 || (controls.length===1 && controls[0].closest('p-table')!==owner))
   return {status:'invalid'};
 return {status:controls.length===1?'ready':'absent', marker:markers[0].innerText};
}'''

# A reverse traversal requires explicit edge controls on the same owned grid.
# An absent, hidden or ambiguous button cannot prove either edge.
NATIVE_PAGINATOR_EDGE_JS = r'''(owner, {enabled, disabled}) => {
 if (!owner.isConnected || owner.ownerDocument!==document) return null;
 const one = selector => {
   const matches=owner.querySelectorAll(selector);
   if (matches.length!==1 || matches[0].closest('p-table')!==owner) return null;
   const element=matches[0];
   return element.getClientRects().length &&
     !element.closest('[hidden],[aria-hidden="true"]') &&
     getComputedStyle(element).visibility==='visible' ? element : null;
 };
 const marker=one('.p-paginator-current');
 const active=one('.p-paginator-'+enabled);
 const inactive=one('.p-paginator-'+disabled);
 const disabledSelector=':disabled,[disabled],.p-disabled';
 if (!marker || !active || !inactive || !inactive.matches(disabledSelector) ||
     active.matches(disabledSelector) || active.closest('[aria-disabled="true"]')) return null;
 const text=marker.innerText;
 return text.trim() ? text : null;
}'''

# Recheck the exact inspected marker and the same unique owned control at
# click time, then delegate to the existing inspected actionability contract.
# No synthesized request, page-size selection, DOM body read or shortcut.
NATIVE_PAGINATOR_CLICK_JS = r'''(owner, {selector, marker}) => {
 if(!owner.isConnected || owner.ownerDocument!==document) return false;
 const markers=owner.querySelectorAll('.p-paginator-current');
 if(markers.length!==1 || markers[0].closest('p-table')!==owner ||
    markers[0].innerText!==marker) return false;
 const controls=owner.querySelectorAll(selector);
 if(controls.length!==1 || controls[0].closest('p-table')!==owner) return false;
 return (OWNED_CLICK)(controls[0],owner);
}'''.replace('OWNED_CLICK', '(' + PAGINATOR_CLICK_JS + ')')


# The cursor takes its expected route from the detail snapshot that first
# trusted this table, never from the live document after the initial read.
# A route that already changed before cursor creation is kept as the expected
# route, so the first owner check refuses before any click. Direct cursor
# callers pass only the owner, which keeps the live document route.
TABLE_CURSOR_INIT_JS = r'''(owner, options) => {
 const ownerTag='p-table', datatable='.p-datatable';
 const {table=null, href=null}=options || {};
 if(table && (!table.isConnected ||
    (table.closest(ownerTag)||table.closest(datatable)||table.parentElement)!==owner))
   throw new Error('Pinned table detached or owner changed before cursor init');
 return {
  owner,
  pinned:Boolean(table),
  table:table || null,
  document:owner.ownerDocument, href:href || owner.ownerDocument.location.href,
  created:performance.now(), deadline:null, seen:new Set(), pending:null
 };
}'''

TABLE_CURSOR_OWNER_JS = r'''cursor => {
 const owner=cursor.owner;
 if(!owner.isConnected || owner.ownerDocument!==cursor.document ||
    document!==cursor.document || document.location.href!==cursor.href)
   return 'owner_changed';
 if(cursor.pinned){
   const table=cursor.table;
   if(!table || !table.isConnected) return 'table_missing';
   if((table.closest('p-table')||table.closest('.p-datatable')||table.parentElement)!==owner)
     return 'owner_changed';
   if((PINNED_AMBIGUOUS)(owner, table)) return 'table_ambiguous';
   return '';
 }
 const owned=[...owner.querySelectorAll('table')].filter(table =>
   table.isConnected &&
   (table.closest('p-table')||table.closest('.p-datatable')||table.parentElement)===owner);
 return owned.length===1 ? '' : owned.length ? 'table_ambiguous' : 'table_missing';
}'''.replace('PINNED_AMBIGUOUS', PINNED_AMBIGUOUS_PAGINATION_JS)

import coretax_capture_budget as _capture_budget

TABLE_OVERLAY_LEGACY_TIMEOUT_MS = _capture_budget.TABLE_OVERLAY_LEGACY_TIMEOUT_MS
TABLE_OVERLAY_TIMEOUT_MS = _capture_budget.TABLE_OVERLAY_TIMEOUT_MS
_DeadlineExpired = _capture_budget._DeadlineExpired
_check_cancel = _capture_budget._check_cancel
_renderer_ceiling_ms = _capture_budget._renderer_ceiling_ms


def _require_deadline(deadline, check_cancel):
    return _capture_budget._require_deadline(deadline, check_cancel, clock=time)


def _bounded_rpc(dispatch_deadline, accept_deadline, check_cancel, operation):
    return _capture_budget._bounded_rpc(
        dispatch_deadline, accept_deadline, check_cancel, operation, clock=time)


def _overlay_wait(page, deadline, check_cancel, on_timeout=None):
    return _capture_budget._overlay_wait(
        page, deadline, check_cancel, on_timeout, wait_idle=wait_idle, clock=time)


def _overlay_wait_budget(deadline):
    return _capture_budget._overlay_wait_budget(deadline, clock=time)


def _preparation_overran(pre_read_deadline, check_cancel):
    return _capture_budget._preparation_overran(pre_read_deadline, check_cancel, clock=time)


def _record_preparation_overrun(preparation_started):
    return _capture_budget._record_preparation_overrun(
        preparation_started, diagnostic_clock=_diagnostic_clock)

TABLE_CURSOR_ADVANCE_JS = r'''(cursor, options) => {
 const started=performance.now();
 const refusal=(CHECK_OWNER)(cursor);
 if(refusal) return {status:'refused',refusal};
 const owner=cursor.owner;
 const next=owner.querySelector('.p-paginator-next:not([disabled]):not(.p-disabled)');
 if(!next) return {status:'done'};
 if(!options.allow) return {status:'page_limit'};
 if(!Number.isFinite(options.remaining_ms) || options.remaining_ms<=0)
   return {status:'budget'};
 // The host table deadline is authoritative. It is re-derived from cursor
 // creation on every dispatch and clamped to the hard ceiling, so a verified
 // page may extend it while a queued command can never extend it further:
 // the mapping is absolute from creation, never from dispatch time.
 cursor.deadline=cursor.created+Math.min(options.remaining_ms,
   Number.isFinite(options.ceiling_ms)?options.ceiling_ms:180000);
 // Overlay readiness budget comes from the same host constant as the legacy
 // wait_idle path, so both readiness deadlines can never drift apart.
 cursor.overlayMs=Number.isFinite(options.overlay_ms)?options.overlay_ms:OVERLAY_MS_FALLBACK;
 if(performance.now()>=cursor.deadline) return {status:'budget'};
 const state=(READ_STATE)(owner,cursor.table);
 if(cursor.pending!==null || cursor.seen.has(state))
   return {status:'refused',refusal:'repeated_state'};
 if(performance.now()>=cursor.deadline) return {status:'budget'};
 cursor.seen.add(state);
 cursor.pending=state;
 if(!(CLICK_NEXT)(next,owner,cursor.deadline))
   return {status:performance.now()>=cursor.deadline?'budget':'unavailable'};
 return {status:'advanced',renderer_ms:performance.now()-started};
}'''.replace('CHECK_OWNER', TABLE_CURSOR_OWNER_JS).replace('READ_STATE', TABLE_STATE_JS).replace('CLICK_NEXT', PAGINATOR_CLICK_JS)

TABLE_CURSOR_POLL_JS = r'''cursor => {
 // A changed owner is surfaced to the atomic snapshot's fixed refusal gate;
 // it never authorizes cells or a replacement owner.
 if((CHECK_OWNER)(cursor)) return true;
 return (READ_STATE)(cursor.owner,cursor.table)!==cursor.pending;
}'''.replace('CHECK_OWNER', TABLE_CURSOR_OWNER_JS).replace('READ_STATE', TABLE_STATE_JS)

# Snapshot the unique table inside the exact paginator owner captured
# before the click. An old locator may no longer resolve after a DOM re-render.
# The previously verified owner is never replaced by a document-wide search.
TABLE_VERIFIED_JS = r'''async (owner, cursor) => {
 if(cursor){
   const refusal=cursor.owner===owner ? (CHECK_OWNER)(cursor) : 'owner_changed';
   if(refusal) return {refusal};
   if(performance.now()>=cursor.deadline) return {budget:true};
   // Combine the old global overlay/settling wait with this owned snapshot.
   // Pending slices return to Python for Stop; neither deadline is refreshed.
   if(cursor.idleDeadline==null) cursor.idleDeadline=Math.min(cursor.deadline,performance.now()+(cursor.overlayMs||OVERLAY_MS_FALLBACK));
   const sliceEnd=Math.min(cursor.deadline,cursor.idleDeadline,performance.now()+1000);
   while(true){
     const changed=(CHECK_OWNER)(cursor);
     if(changed) return {refusal:changed};
     const now=performance.now();
     if(now>=cursor.deadline) return {budget:true};
     if(now>=cursor.idleDeadline) return {idle_timeout:true};
     const loading=[...document.querySelectorAll('.p-datatable-loading-overlay,.p-blockui')].some(e=>{
       const r=e.getBoundingClientRect(),style=getComputedStyle(e);
       return r.width>0 && r.height>0 && style.visibility!=='hidden' && style.visibility!=='collapse';
     });
     if(loading) cursor.idleSince=null;
     else if(cursor.idleSince==null) cursor.idleSince=now;
     if(cursor.idleSince!==null && now-cursor.idleSince>=180) break;
     // Non-business enum: which existing readiness gate was still active.
     if(now>=sliceEnd) return {pending:true,
       pending_reason:loading?'overlay':'settle'};
     await new Promise(resolve=>setTimeout(resolve,Math.min(40,sliceEnd-now)));
   }
 }
  const started=cursor ? performance.now() : null;
 if(!owner.isConnected) return {refusal:'owner_changed'};
 let captureTable;
 if(cursor && cursor.pinned){
   captureTable=cursor.table;
   if(!captureTable || !captureTable.isConnected) return {refusal:'table_missing'};
   const nearest=captureTable.closest('p-table')||captureTable.closest('.p-datatable')||captureTable.parentElement;
   if(nearest!==owner) return {refusal:'table_missing'};
   if((PINNED_AMBIGUOUS)(owner, captureTable)) return {refusal:'table_ambiguous'};
 } else {
   const owned=[...owner.querySelectorAll('table')].filter(table =>
      table.isConnected &&
      (table.closest('p-table')||table.closest('.p-datatable')||table.parentElement)===owner);
   if(owned.length!==1)
      return {refusal:owned.length?'table_ambiguous':'table_missing'};
   captureTable=owned[0];
 }
 const data=(CAPTURE_TABLE)(captureTable);
 const state=(CAPTURE_STATE)(owner,captureTable);
 if(cursor){
   if(cursor.pending===null || cursor.seen.has(state)) return {refusal:'repeated_state'};
   if(performance.now()>=cursor.deadline) return {budget:true};
   cursor.pending=null;
   cursor.idleSince=null;
   cursor.idleDeadline=null;
   const packed=JSON.stringify(data);
   return {packed,renderer_ms:performance.now()-started};
 }
 return {data,state};
}'''.replace('PINNED_AMBIGUOUS', PINNED_AMBIGUOUS_PAGINATION_JS).replace('CHECK_OWNER', TABLE_CURSOR_OWNER_JS).replace('CAPTURE_TABLE', TABLE_JS).replace('CAPTURE_STATE', TABLE_STATE_JS)

# Large Corporate tables: one guarded browser round-trip can contain the
# inspected Next click, page-state transition and owned atomic snapshot.
# If the state has not changed within one bounded renderer slice, resume the
# original Python poll/read path. A returned snapshot never bypasses Stop,
# ownership, source identity or the total table budget.
# The JS fallback is the host constant, not a second literal: a future caller
# that omits overlay_ms cannot silently regress to the retired 45 s cap.
TABLE_CURSOR_ADVANCE_JS = TABLE_CURSOR_ADVANCE_JS.replace(
    'OVERLAY_MS_FALLBACK', str(TABLE_OVERLAY_TIMEOUT_MS))
TABLE_VERIFIED_JS = TABLE_VERIFIED_JS.replace(
    'OVERLAY_MS_FALLBACK', str(TABLE_OVERLAY_TIMEOUT_MS))

TABLE_CURSOR_TURN_JS = r'''async (cursor, options) => {
 const started=performance.now();
 const advance=(ADVANCE)(cursor,options);
 const outcome=(snapshot)=>{
   if(snapshot===null) return 'late_state';
   if(snapshot?.pending) return snapshot.pending_reason==='overlay'?
     'pending_overlay':'pending_settle';
   if(snapshot?.refusal) return 'refused';
   if(snapshot?.budget) return 'budget';
   if(snapshot?.idle_timeout) return 'idle_timeout';
   if(typeof snapshot?.packed==='string') return 'ready';
   return 'unavailable';
 };
 const done=(snapshot)=>({
   ...advance, snapshot, turn_outcome:outcome(snapshot),
   turn_renderer_ms:performance.now()-started
 });
 if(advance.status!=='advanced')
   return {...advance,turn_outcome:'not_advanced',
           turn_renderer_ms:performance.now()-started};
 const owner=cursor.owner;
 const stopAt=Math.min(cursor.deadline,performance.now()+850);
 while(true){
   const refusal=(CHECK_OWNER)(cursor);
   if(refusal) return done({refusal});
   const now=performance.now();
   if(now>=cursor.deadline) return done({budget:true});
   if((READ_STATE)(owner)!==cursor.pending) break;
   if(now>=stopAt) return done(null); // Python's original state poll follows.
   await new Promise(resolve=>setTimeout(resolve,Math.min(120,stopAt-now)));
 }
 return done(await (VERIFIED)(owner,cursor));
}'''.replace('ADVANCE', TABLE_CURSOR_ADVANCE_JS
).replace('CHECK_OWNER', TABLE_CURSOR_OWNER_JS
).replace('READ_STATE', STATE_JS
).replace('VERIFIED', TABLE_VERIFIED_JS)



class CaptureCancelled(KeyboardInterrupt):
    """Lewati penanganan Exception per SPT agar Stop tetap menghasilkan PARTIAL."""


class SessionExpiring(CaptureCancelled):
    """Session token expired mid-capture; stop early with a fixed user-facing reason."""
    public_message = ('Sesi login berakhir sebelum pengambilan selesai. '
                      'Silakan login kembali, lalu lanjutkan dengan --resume.')


class PortalAccessBlocked(CaptureCancelled):
    """Confirmed portal access refusal; unwind recovery just as Stop does."""

    public_message = ('Coretax membatasi akses karena pola akses menyerupai bot. '
                      'Pengambilan dihentikan; checkpoint lokal yang tersedia tetap disimpan.')


_PORTAL_BLOCK_TEXT = re.compile(r'\bpola\s+akses\s+menyerupai\s+bot\b', re.IGNORECASE)
# Only visible warning/heading or top-level message paragraphs, not grid or
# taxpayer fields. Do not read or retain arbitrary page/response text.
_PORTAL_BLOCK_SELECTOR = (
    ':is(h1,h2,h3,[role="alert"],[role="alertdialog"],.p-toast-message,'
    '.p-dialog,body > p):visible:not(table *):not([role="grid"] *):not(form *)'
    ':not(:has(table,[role="grid"],form,input,textarea))')


def _refuse_confirmed_portal_block(page, check_cancel, *, stage, point, pages=None):
    """One read-only, non-waiting probe at a recovery boundary; no retries."""
    _check_cancel(check_cancel)
    try:
        detected = False
        if trusted_origin(page.url):
            # innerText excludes hidden child content of otherwise visible
            # warning containers. Only the boolean crosses the browser boundary.
            detected = page.locator(_PORTAL_BLOCK_SELECTOR).evaluate_all(
                '(els, pattern) => els.some(e => new RegExp(pattern, "i").test(e.innerText || ""))',
                _PORTAL_BLOCK_TEXT.pattern)
    except (AttributeError, PlaywrightError):
        # Missing/detached UI is not evidence of an automation block.
        _check_cancel(check_cancel)
        return
    _check_cancel(check_cancel)
    if detected is True:
        diagnostics.record('portal.access_blocked', level='WARNING', stage=stage,
                           portal_block_reason='automation_blocked',
                           portal_block_point=point, pages=pages, status='BLOCKED')
        raise PortalAccessBlocked(PortalAccessBlocked.public_message)


TABLE_PAGE_PACING_SECONDS = 0.35
TABLE_PAGE_PACING_JITTER_SECONDS = 0.25

# The poll used to sleep 120 ms in Python and then issue a round trip, so a
# 30 s page cost ~250 RPCs and that burst is what the portal's WAF reacted to.
# The wait now runs in the renderer: one call covers a whole slice, and the
# predicate is re-evaluated on a fixed interval rather than every frame
# (STATE_JS serialises every row, so raf polling would peg the CPU on a
# 500-row table).
TABLE_POLL_SLICE_MS = 1000
TABLE_POLL_INTERVAL_MS = 500


def _wait_for_advance(page, cursor, container, state, timeout_ms):
    """Block until the grid advances, for at most ``timeout_ms``.

    Returns normally when the state changed and raises PlaywrightTimeoutError
    when the slice elapsed first; the caller treats the latter as "not yet"
    rather than as a failure. The predicate runs in the renderer, so waiting
    costs one RPC per slice instead of one per 120 ms.
    """
    if cursor is not None:
        page.wait_for_function(TABLE_CURSOR_POLL_JS, arg=cursor,
                               timeout=timeout_ms, polling=TABLE_POLL_INTERVAL_MS)
        return
    expression = f'(container) => ({STATE_JS})(container) !== {json.dumps(state)}'
    page.wait_for_function(expression, arg=container,
                           timeout=timeout_ms, polling=TABLE_POLL_INTERVAL_MS)


def _pace_between_pages(page, deadline, check_cancel):
    """Pause briefly between page turns.

    The portal's WAF flags bursty access, and a tight pagination loop issues a
    click and a poll back to back for every page. A sub-second jittered pause
    removes the burst signature without changing what is read or how much is
    read, so it costs a few seconds across a ten-page table and nothing else.

    The pause never runs past the deadline, and Stop still wins: it is checked
    before the wait and again after it.
    """
    _check_cancel(check_cancel)
    if deadline is not None and time.monotonic() >= deadline:
        return
    # B311 is about cryptographic randomness; this only spaces out requests.
    jitter = random.uniform(0, TABLE_PAGE_PACING_JITTER_SECONDS)  # nosec B311
    delay = TABLE_PAGE_PACING_SECONDS + jitter
    if deadline is not None:
        delay = min(delay, max(0.0, deadline - time.monotonic()))
    if delay <= 0:
        return
    page.wait_for_timeout(delay * 1000)
    _check_cancel(check_cancel)


def _empty_partial_table(ordinal):
    """A table that was never read: fail-closed, with no invented rows.

    Used when preparation overran its allowance or the absolute ceiling was
    already exhausted. The shape matches a real capture so the exporter can
    still render an empty sheet and the audit can report the failure.
    """
    return {'name': f'Tabel {ordinal}', 'complete': False,
            'warning': TABLE_CAPTURE_BUDGET_WARNING,
            'headers': [], 'rows': [], 'footer': [], 'footer_spans': [],
            'pages': 0, 'body_row_count': 0}


# Bound to one original large-table First wait, not ordinary other waits.
# ContextVar keeps the existing wait_idle(page) call and its 180ms settle.
_FIRST_PAGE_TIMING_SCOPE = ContextVar('spt_first_page_timing_scope', default=None)


@contextmanager
def _timed_first_page_operation(stage, ordinal, max_page_size, observer=None):
    '''Measure an original call only; never inspect page or authorize readiness.'''
    if max_page_size < 250 or not diagnostics.active():
        yield
        return
    started = _diagnostic_clock()
    cpu_started = time.thread_time()
    returned = False
    if stage == 'first_overlay_wait' and observer is not None:
        observer.first_overlay_started = started
        observer.first_overlay_finished_count = 0
        observer.first_overlay_last_finished_ms = None
    try:
        yield
        returned = True
    finally:
        elapsed_ms = max(0, (_diagnostic_clock() - started) * 1000)
        cpu_ms = max(0, (time.thread_time() - cpu_started) * 1000)
        fields = dict(table_first_page_step=stage,
                      table_first_page_outcome='returned' if returned else 'raised',
                      form_ordinal=_INITIAL_FORM_ORDINAL.get(),
                      table_ordinal=ordinal,
                      duration_ms=elapsed_ms,
                      table_rpc_thread_cpu_ms=cpu_ms)
        if stage == 'first_overlay_wait' and observer is not None:
            fields['table_first_page_finished_requests'] = observer.first_overlay_finished_count
            if observer.first_overlay_last_finished_ms is not None:
                fields['table_first_page_last_finish_ms'] = observer.first_overlay_last_finished_ms
            observer.first_overlay_started = None
        try:
            diagnostics.record('table.first_page_timing', **fields)
        except Exception:  # nosec B110 - Optional diagnostic must not mask original wait/Stop.
            pass  # No control-flow or result authority in this recorder.




def wait_idle(page, timeout_ms=TABLE_OVERLAY_LEGACY_TIMEOUT_MS, *, settle=True):
    scope = _FIRST_PAGE_TIMING_SCOPE.get()
    with (_timed_first_page_operation('first_overlay_wait', *scope)
          if scope is not None else nullcontext()):
        # Live L3 table 3 kept its loading overlay up past the old 45 s cap and
        # aborted the whole panel as capture_timeout. A slow server-bound grid
        # is not a stall: the overlay is still the authoritative readiness
        # signal, so table readiness gets the same order of headroom as the
        # page budget. Non-table callers pass TABLE_OVERLAY_LEGACY_TIMEOUT_MS.
        # The wait stays a single locator call so the diagnostic call sequence
        # and the documented Stop check points are unchanged. Stop during the
        # wait is bounded by timeout_ms, which is why non-table callers keep
        # the shorter legacy budget.
        page.locator('.p-datatable-loading-overlay:visible,.p-blockui:visible').first.wait_for(
            state='hidden', timeout=timeout_ms)
    if not settle:
        # Callers either verify panel readiness next or already observed a
        # paginator marker change before this overlay wait.
        return
    with (_timed_first_page_operation('first_settle_wait', *scope)
          if scope is not None else nullcontext()):
        page.wait_for_timeout(180)


def _table_reports_no_rows(container, check):
    total = container.query_selector('.p-paginator-current')
    check()
    if not total:
        return False
    total_text = total.inner_text()
    check()
    return bool(re.search(r'(?:dari|of)\s+0\s', total_text, re.I))


def _empty_grid_already_bounded(container, max_page_size, check):
    """An empty grid already inside the cap needs no picker interaction."""
    current = container.query_selector('.p-paginator-rpp-options .p-dropdown-label')
    check()
    if not current:
        return False
    selected = current.inner_text().strip()
    check()
    return (selected.isascii() and selected.isdecimal()
            and int(selected) <= max_page_size)


def _enforce_page_size_cap(container, max_page_size, check, enforce=True):
    if not enforce:
        return
    current = container.query_selector('.p-paginator-rpp-options .p-dropdown-label')
    check()
    if not current:
        raise RuntimeError('Paginator page size label is missing')
    selected = current.inner_text().strip()
    check()
    if not selected.isascii() or not selected.isdecimal() or int(selected) > max_page_size:
        raise RuntimeError('Paginator page size exceeds caller cap')


def maximize_page_size(page, container, *, max_page_size=100, deadline=None,
                       check_cancel=None, enforce_cap=False):
    """Choose the largest inspected option within the caller's bounded limit.

    ``deadline`` bounds the several browser RPCs and the click this helper
    issues. ``check_cancel`` gives Stop the same authority here as everywhere
    else: it is checked before every step and before the option click.
    Callers that pass neither keep the previous unbounded behaviour. With
    ``enforce_cap``, detail capture fails closed when no bounded option exists
    and the current selection remains above the caller's cap.
    """
    def check():
        _check_cancel(check_cancel)
        if deadline is not None and time.monotonic() >= deadline:
            raise _DeadlineExpired()

    check()
    # An empty grid still has to honour the caller's cap when it can: a
    # supported bounded option is selected so the pinned guard can accept the
    # empty result. An already-bounded empty grid skips the picker entirely,
    # so a disabled Size control cannot stall capture. Inventory callers keep
    # their original early return.
    if _table_reports_no_rows(container, check):
        if not enforce_cap or _empty_grid_already_bounded(container, max_page_size, check):
            return False
    trigger = container.query_selector('.p-paginator .p-dropdown-trigger')
    check()
    if not trigger:
        return False
    trigger.evaluate('(e)=>e.click()')
    check()
    options = page.locator('.p-dropdown-items li:visible')
    options.first.wait_for(state='visible', timeout=5000)
    check()
    option_texts = options.all_inner_texts()
    check()
    numeric = [(int(text.strip()), i) for i, text in enumerate(option_texts) if text.strip().isdigit() and int(text.strip()) <= max_page_size]
    if numeric:
        maximum, index = max(numeric)
        current = container.query_selector('.p-paginator-rpp-options .p-dropdown-label')
        check()
        if current:
            current_text = current.inner_text()
            check()
            if current_text.strip() == str(maximum):
                # Re-selecting the same option can trigger another server load.
                page.keyboard.press('Escape')
                return False
        options.nth(index).evaluate('(e)=>e.click()')
        check()
        if deadline is not None:
            _overlay_wait(page, deadline, check_cancel)
        else:
            wait_idle(page, timeout_ms=TABLE_OVERLAY_TIMEOUT_MS)
    else:
        page.keyboard.press('Escape')
    _enforce_page_size_cap(container, max_page_size, check, enforce_cap)
    return bool(numeric)


def _click_table_paginator(control, container, check_cancel):
    _check_cancel(check_cancel)
    # Only inspected read-only pagination may bypass pointer interception by
    # sticky headers. Hidden/disabled/detached or foreign controls still fail closed.
    clicked = control.evaluate(PAGINATOR_CLICK_JS, container)
    if clicked is not True:
        raise RuntimeError('Unavailable or unsupported pagination control')


# Production SPT detail grids prefer 50 rows per DOM page (issue #672; design
# docs/superpowers/specs/2026-12-30-spt-detail-page-size-design.md). The
# paginator helper still chooses the largest visible numeric option at or below
# this cap, so a grid that only offers 10 or 25 keeps its supported option.
DETAIL_TABLE_PAGE_SIZE = 50
TABLE_CAPTURE_BUDGET_SECONDS = 180
# Preparation (page-size selection, pilot guard, first-page navigation,
# Previous-control inspection and rewind) is bounded separately from
# pagination. Live 2 Dec 2026: preparation consumed 158.5 s of the 180 s
# initial budget, leaving 20.6 s for a page that needed 68.6 s, so a table
# that had captured 4,654 rows the day before truncated at 500. Readiness and
# page traversal have different cost profiles; charging one against the other
# makes a slow-but-healthy preparation silently starve pagination. Each phase
# now earns its own allowance under the single unchanged ceiling.
TABLE_PRE_READ_BUDGET_SECONDS = 180
# A verified page earns the next page's bounded allowance. A flat per-table
# budget silently truncated legitimately large grids (live: 60+ server-bound
# pages at ~20 s each), so the host deadline scales with proven progress
# instead of page count. A stalled page earns nothing and still expires.
# Live worst case measured on a 500-row L3 page: 34 s click + 29 s DOM read =
# 62.7 s, which overran the previous 60 s allowance by 2.7 s. Keep at least 2x
# headroom over that so a slow-but-progressing page is never cut off.
TABLE_CAPTURE_PAGE_BUDGET_SECONDS = 120
# Hard ceiling per table: the rolling allowance can never extend past this, so
# an unbounded grid still terminates and still fails loudly as PARTIAL.
TABLE_CAPTURE_MAX_SECONDS = 1800

_INITIAL_FORM_ORDINAL = ContextVar('spt_initial_loading_form_ordinal', default=1)
class _InitialLoadingDiagnostics:
    """One optional held-owner preparation observer, never capture authority."""

    _MAX_REQUESTS = 64
    def __init__(self, page, ordinal):
        self.page = page
        self.ordinal = ordinal
        self.form_ordinal = _INITIAL_FORM_ORDINAL.get()
        self.started = _diagnostic_clock()
        self.stage = 'prepare_entry'
        self.first_overlay_started = None
        self.first_overlay_finished_count = 0
        self.first_overlay_last_finished_ms = None
        self.requests = {}
        self.counts = {'observed': 0, 'finished': 0, 'failed': 0}
        self.overflow = False
        self.listeners = []
        for name, callback in (('request', self._on_request),
                               ('requestfinished', self._on_finished),
                               ('requestfailed', self._on_failed)):
            try:
                page.on(name, callback)
                self.listeners.append((name, callback))
            except Exception:
                # Optional diagnostic listener registration is best effort.
                self.overflow = True
                break

    def _on_request(self, request):
        try:
            if request in self.requests:
                return
            if len(self.requests) >= self._MAX_REQUESTS:
                self.overflow = True
                return
            # Request objects only: never read headers, URL, data or response.
            self.requests[request] = [self.stage, 'pending']
            self.counts['observed'] += 1
        except Exception:
            self.overflow = True

    def _done(self, request, state):
        try:
            entry = self.requests.get(request)
            if entry is not None and entry[1] == 'pending':
                entry[1] = state
                self.counts[state] += 1
                # Existing unbound request-object lifecycle only; no headers,
                # URL, payload, response or follow-up browser request is read.
                if state == 'finished' and self.first_overlay_started is not None:
                    self.first_overlay_finished_count += 1
                    self.first_overlay_last_finished_ms = max(
                        0, (_diagnostic_clock() - self.first_overlay_started) * 1000)
        except Exception:
            self.overflow = True

    def _on_finished(self, request):
        self._done(request, 'finished')

    def _on_failed(self, request):
        self._done(request, 'failed')

    def emit(self, stage, *, error=None):
        try:
            # Never attach CDP on a timeout/Stop path. Request-object metrics
            # are value-free, but cannot prove the owner of a visible overlay.
            diagnostics.record('table.initial_loading',
                level='WARNING' if error is not None else 'INFO', error=error,
                table_initial_stage=stage, table_loading_scope='unavailable',
                table_loading_first_match='unavailable', table_owner_state='unavailable',
                table_request_scope='unavailable' if self.overflow else 'other_unbound',
                table_request_observed=self.counts['observed'],
                table_request_finished=self.counts['finished'],
                table_request_failed=self.counts['failed'],
                table_request_pending=sum(v[1] == 'pending' for v in self.requests.values()),
                form_ordinal=self.form_ordinal, table_ordinal=self.ordinal,
                duration_ms=(_diagnostic_clock() - self.started) * 1000)
        except Exception:
            # Always preserve the original timeout/Stop/capture outcome.
            return None


    def close(self):
        for event, handler in reversed(self.listeners):
            try:
                self.page.remove_listener(event, handler)
            except Exception:  # nosec B110 - Optional listener cleanup cannot mask capture errors.
                pass  # Optional listener cleanup must not mask capture results.
        self.listeners.clear()
        self.requests.clear()



def _snapshot_diagnostic_outcome(reply):
    """Closed enum only; never inspect or emit captured page data."""
    if type(reply) is not dict:
        return 'unavailable'
    if reply.get('pending') is True:
        return ('pending_overlay' if reply.get('pending_reason') == 'overlay'
                else 'pending_settle')
    if 'refusal' in reply:
        return 'refused'
    if reply.get('budget') is True:
        return 'budget'
    if reply.get('idle_timeout') is True:
        return 'idle_timeout'
    if type(reply.get('packed')) is str:
        return 'ready'
    return 'unavailable'


def _record_large_table_reset(stage, started, ordinal, max_page_size, clicks,
                              *, first_lookup_source=None):
    """Bounded preparation timings; only large-table candidates, no DOM values."""
    if max_page_size >= 250:
        diagnostics.record('table.reset_timing', table_reset_step=stage,
                           table_first_lookup_source=first_lookup_source,
                           form_ordinal=_INITIAL_FORM_ORDINAL.get(),
                           table_ordinal=ordinal, count=clicks,
                           duration_ms=(_diagnostic_clock() - started) * 1000)


@contextmanager
def _timed_rewind_operation(timings, stage):
    """Aggregate timings of original calls, without extra page/DOM operations."""
    if timings is None:
        yield
        return
    started = _diagnostic_clock()
    try:
        yield
    finally:
        duration_ms = (_diagnostic_clock() - started) * 1000
        current = timings.setdefault(stage, [0.0, 0])
        current[0] += duration_ms
        current[1] += 1


# Passive timing wraps existing Playwright RPCs only: it never sends its own
# browser command, alters JS, sets a timeout or authorizes a capture result.
# At most 48 fixed-category timing records and 48 paired start markers per
# large table, regardless of page count.
# Python thread CPU excludes CPU on Playwright's Node/browser processes; a
# tiny CPU time against large wall time proves waiting, not which process caused it.
PASSIVE_RPC_MAX_EVENTS_PER_TABLE = 48
# At most eight pairs of *local* process snapshots per table, opt-in only.
# The caps sample the original pilot label and first genuine Previous lookup,
# plus up to three original advance/snapshot calls each.
HOST_CPU_STAGE_SAMPLES = {'pilot_label_lookup': 1, 'previous_lookup': 1,
                          'cursor_advance': 3, 'cursor_snapshot': 3,
                          'cursor_turn': 3}


def _host_cpu_snapshot():
    try:
        return owned_process_cpu.snapshot()
    except Exception:  # nosec B110 - Optional Win32 diagnostics cannot mask original RPC/Stop.
        return None




@contextmanager
def _timed_existing_rpc(stage, ordinal, max_page_size, slots, host_cpu_slots=None):
    if (max_page_size < 250 or not diagnostics.active()
            or slots[0] >= PASSIVE_RPC_MAX_EVENTS_PER_TABLE):
        yield None
        return
    cpu_before = None
    cpu_selected = (host_cpu_slots is not None
                    and os.environ.get('SPT_DIAG_HOST_CPU') == '1'
                    and owned_process_cpu.supported()
                    and stage in HOST_CPU_STAGE_SAMPLES
                    and host_cpu_slots.get(stage, 0) < HOST_CPU_STAGE_SAMPLES[stage])
    if cpu_selected:
        host_cpu_slots[stage] = host_cpu_slots.get(stage, 0) + 1
        cpu_before = _host_cpu_snapshot()
    # Queue a bounded marker before the existing RPC wrapper yields. A
    # forced-stop trace may end before its matching timing event is written.
    # This is a dispatch boundary, not proof that the renderer received it.
    rpc_sequence = slots[0] + 1
    try:
        diagnostics.record('table.existing_rpc_started',
                           table_existing_rpc_stage=stage,
                           table_rpc_sequence=rpc_sequence,
                           form_ordinal=_INITIAL_FORM_ORDINAL.get(), table_ordinal=ordinal)
    except Exception:  # nosec B110 - Optional marker must not mask the RPC/Stop.
        pass  # nosec B110 - Preserve original operation even if the logger fails.
    started = _diagnostic_clock()
    cpu_started = time.thread_time()
    observation = {}
    returned = False
    try:
        yield observation
        returned = True
    finally:
        # Only local clocks and an allowlisted, bounded diagnostic event.
        # Neither this observer nor its failure changes the wrapped RPC result.
        wall_ms = (_diagnostic_clock() - started) * 1000
        cpu_ms = (time.thread_time() - cpu_started) * 1000
        # Snapshot after the original elapsed measurement: Win32 enumeration
        # must not inflate the measured browser-RPC wall duration.
        cpu_after = _host_cpu_snapshot() if cpu_selected else None
        slots[0] += 1
        fields = dict(table_existing_rpc_stage=stage,
                      table_rpc_sequence=rpc_sequence,
                      table_existing_rpc_outcome='returned' if returned else 'raised',
                      form_ordinal=_INITIAL_FORM_ORDINAL.get(), table_ordinal=ordinal,
                      duration_ms=wall_ms, table_rpc_thread_cpu_ms=cpu_ms)
        if cpu_selected:
            try:
                delta = owned_process_cpu.paired_cpu_delta(cpu_before, cpu_after)
            except Exception:  # nosec B110 - Optional CPU evidence cannot mask capture.
                delta = None
            fields['table_host_cpu_state'] = 'paired' if delta is not None else 'unavailable'
            if delta is not None:
                fields['table_rpc_direct_child_cpu_ms'] = delta[0]
                fields['table_rpc_nested_child_cpu_ms'] = delta[1]
        renderer_ms = observation.get('renderer_ms')
        if (type(renderer_ms) in (int, float) and 0 <= renderer_ms <= wall_ms):
            fields['table_rpc_renderer_ms'] = renderer_ms
            fields['table_rpc_residual_ms'] = max(0, wall_ms - renderer_ms)
        # Fixed, bounded result categories only: never store snapshot data,
        # paginator state, source labels or browser error text.
        if stage == 'cursor_turn':
            fields['table_cursor_turn_outcome'] = observation.get('cursor_outcome')
        elif stage == 'cursor_snapshot':
            fields['table_cursor_snapshot_outcome'] = observation.get('snapshot_outcome')
        try:
            diagnostics.record('table.existing_rpc_timing', **fields)
        except Exception:  # nosec B110 - Optional diagnostics may never mask capture or Stop.
            # Only suppress a logger failure; the wrapped RPC's error/Stop
            # continues to propagate unchanged through the generator.
            pass  # nosec B110 - Deliberate best-effort diagnostic containment.


def _observe_dom_rpc_delay(owner, selector, *, stage, ordinal, max_page_size,
                           capture_deadline, check_cancel):
    """Opt-in, bounded-count diagnostic; never supplies capture/click authority.

    Only active when explicitly requested for a diagnostic operator run.
    The probe's result is never used to select/authorize paginator actions.
    Its extra synchronous browser RPC *can* still consume the table deadline,
    change remaining page coverage, and cannot be cancelled once dispatched.
    Only its own exceptions are contained; capture errors/Stop retain authority.
    """
    guard_seconds = DOM_RPC_DIAGNOSTIC_MIN_REMAINING_SECONDS.get(stage)
    if (max_page_size < 250 or not diagnostics.active()
            or os.environ.get('SPT_DIAG_DOM_RPC_PROBE') != '1'
            or guard_seconds is None
            or capture_deadline - time.monotonic() < guard_seconds):
        return
    _check_cancel(check_cancel)
    started = _diagnostic_clock()
    try:
        observation = owner.evaluate(DOM_RPC_TIMING_JS, selector)
        duration_ms = (_diagnostic_clock() - started) * 1000
        state = 'unavailable'
        renderer_ms = None
        if type(observation) is dict:
            observed_state = observation.get('status')
            observed_ms = observation.get('renderer_ms')
            if observed_state in ('present', 'absent', 'detached'):
                state = observed_state
            if (type(observed_ms) in (int, float)
                    and 0 <= observed_ms <= min(duration_ms, 604_800_000)):
                renderer_ms = observed_ms
        fields = dict(table_rpc_stage=stage, table_rpc_state=state,
                      form_ordinal=_INITIAL_FORM_ORDINAL.get(),
                      table_ordinal=ordinal, duration_ms=duration_ms)
        if renderer_ms is not None:
            fields['table_rpc_renderer_ms'] = renderer_ms
            fields['table_rpc_residual_ms'] = max(0, duration_ms - renderer_ms)
        diagnostics.record('table.browser_rpc_probe', **fields)
    except Exception as exc:
        # Pure diagnostic failure is contained: never block/replace a real
        # capture outcome or inspect remote error messages.
        diagnostics.record('table.browser_rpc_probe', level='WARNING',
                           error=exc, table_rpc_stage=stage,
                           table_rpc_state='error',
                           form_ordinal=_INITIAL_FORM_ORDINAL.get(),
                           table_ordinal=ordinal,
                           duration_ms=(_diagnostic_clock()-started)*1000)


def capture_table(page, table, ordinal, max_pages, check_cancel=None, *, max_page_size=100,
                  on_page_progress=None, pin_ownership=False, expected_route=None):
    """Baca tabel dengan Stop, batas halaman dan batas waktu satu tabel."""
    with ExitStack() as resources:
        result = _capture_table(page, table, ordinal, max_pages, check_cancel,
                                max_page_size=max_page_size, resources=resources,
                                on_page_progress=on_page_progress,
                                pin_ownership=pin_ownership, expected_route=expected_route)
    # Disposal is allowed during Stop, but must not authorize a successful
    # return (or another capture probe) if cancellation arrived during it.
    _check_cancel(check_cancel)
    if result.get('complete') is False:
        _refuse_confirmed_portal_block(page, check_cancel, stage='details',
                                       point='table_failure', pages=result.get('pages'))
    return result


def _dispose_table_handle(handle):
    try:
        handle.dispose()
    except Exception:
        # Best-effort remote cleanup must not mask Stop or the capture failure.
        return None


def _table_pilot_guard(container_handle, ordinal, max_page_size, pre_read_deadline,
                       check_cancel, passive_rpc_slots, host_cpu_slots, *,
                       enforce_selected=False):
    """Verify the selected page size against the caller's cap.

    ``enforce_selected`` is set by production detail capture. A table with no
    size label has no picker: enforce_cap has already proved there is no
    oversized selection to retain, and a static table keeps its server default.
    """
    guard_started = _diagnostic_clock()
    pilot_absence_proved = False
    pilot_selected = None
    picker_present = False
    try:
        _require_deadline(pre_read_deadline, check_cancel)
        if max_page_size >= 250 or enforce_selected:
            # A previously selected larger page must not bypass the pilot limit.
            # Resolve the same displayed label from the held paginator owner
            # in one browser RPC (not query_selector + remote inner_text).
            # Preserve passive/opt-in CPU attribution around that real call.
            with _timed_existing_rpc('pilot_label_lookup', ordinal, max_page_size,
                                     passive_rpc_slots, host_cpu_slots) as timing:
                with _timed_first_page_operation('pilot_label_lookup', ordinal, max_page_size):
                    label_read = container_handle.evaluate(OWNED_PILOT_LABEL_TEXT_JS)
                    if timing is not None and type(label_read) is dict:
                        timing['renderer_ms'] = label_read.get('renderer_ms')
            # The result is only a bounded structural label, never business
            # data or capture authority. Unexpected shapes fail closed.
            if type(label_read) is not dict:
                raise RuntimeError('L3-B page size exceeds inspected pilot limit')
            picker_present = label_read.get('present') is True
            # A pinned table with no size label has no picker: enforce_cap has
            # already proved there is no oversized selection to retain, and a
            # static table keeps its server default. A present label is always
            # validated against the caller's cap, whatever that cap is.
            if max_page_size >= 250 or (enforce_selected and picker_present):
                with _timed_first_page_operation('pilot_label_text', ordinal, max_page_size):
                    if type(label_read.get('text')) is not str:
                        raise RuntimeError('L3-B page size exceeds inspected pilot limit')
                    selected = label_read['text'].strip()
                if not selected.isascii() or not selected.isdecimal() or int(selected) > max_page_size:
                    raise RuntimeError('L3-B page size exceeds inspected pilot limit')
                pilot_selected = selected
                # Only the admitted 500-row branch may reuse the read-only
                # negative First result; a positive result uses the old guarded
                # Python lookup + click path without extra browser dispatches.
                pilot_absence_proved = (max_page_size >= 500 and int(selected) == 500
                                        and label_read.get('first_absent') is True)
        return False, pilot_absence_proved, pilot_selected, picker_present
    except _DeadlineExpired:
        return True, pilot_absence_proved, pilot_selected, picker_present
    finally:
        _record_large_table_reset('pilot_guard', guard_started, ordinal, max_page_size, 1)


def _table_first_page_reset(page, container_handle, ordinal, max_page_size,
                            pre_read_deadline, check_cancel, observer, pilot_absence_proved):
    first_started = _diagnostic_clock()
    first_clicks = 0
    try:
        _require_deadline(pre_read_deadline, check_cancel)
        lookup_started = _diagnostic_clock()
        first_found = 0
        try:
            first = (None if pilot_absence_proved else container_handle.query_selector(
                '.p-paginator-first:not([disabled]):not(.p-disabled)'))
            first_found = int(first is not None)
        finally:
            _record_large_table_reset(
                'first_lookup', lookup_started, ordinal, max_page_size, first_found,
                first_lookup_source='pilot_absence' if pilot_absence_proved else 'owner_query')
        if first:
            if observer is not None:
                observer.stage = 'first_click'
            # The lookup itself can take a minute on a slow grid, so the
            # allowance is rechecked before the click it would authorize.
            _require_deadline(pre_read_deadline, check_cancel)
            click_started = _diagnostic_clock()
            try:
                _click_table_paginator(first, container_handle, check_cancel)
                first_clicks = 1
            finally:
                _record_large_table_reset('first_click', click_started, ordinal, max_page_size, first_clicks)
            if observer is not None:
                observer.stage = 'first_idle'
            idle_started = _diagnostic_clock()
            # Attribute the global-overlay wait boundary and the 180ms settle,
            # not overlay identity (which needs an extra DOM call and remains
            # unproved). The readiness budget itself is TABLE_OVERLAY_TIMEOUT_MS,
            # clamped to whatever preparation allowance is left.
            _require_deadline(pre_read_deadline, check_cancel)
            scope_token = (_FIRST_PAGE_TIMING_SCOPE.set((ordinal, max_page_size, observer))
                           if observer is not None and max_page_size >= 250 else None)
            try:
                def note_timeout(exc):
                    if observer is not None:
                        observer.emit('first_idle_timeout', error=exc)

                _overlay_wait(page, pre_read_deadline, check_cancel,
                              on_timeout=note_timeout)
            finally:
                if scope_token is not None:
                    _FIRST_PAGE_TIMING_SCOPE.reset(scope_token)
                _record_large_table_reset('first_idle', idle_started, ordinal, max_page_size, 1)
            if observer is not None:
                observer.emit('first_idle_complete')
        return False
    except _DeadlineExpired:
        return True
    finally:
        _record_large_table_reset('first_navigation', first_started, ordinal, max_page_size, first_clicks)


def _rewind_previous_step(page, container_handle, previous_selector, ordinal, max_page_size,
                          pre_read_deadline, check_cancel, passive_rpc_slots, host_cpu_slots,
                          rewind_timings, rewind_clicks):
    previous_handle = None
    try:
        with _timed_existing_rpc('previous_lookup', ordinal, max_page_size,
                                 passive_rpc_slots, host_cpu_slots):
            with _timed_rewind_operation(rewind_timings, 'previous_lookup'):
                if max_page_size >= 250:
                    previous_handle = container_handle.evaluate_handle(
                        OWNED_PREVIOUS_CONTROL_JS, previous_selector)
                    previous = previous_handle.as_element()
                else:
                    previous = container_handle.query_selector(previous_selector)
        if not previous:
            return False
        # The Previous lookup is the expensive step (live: 64 s), so
        # every action it would authorize is rechecked first.
        _require_deadline(pre_read_deadline, check_cancel)
        with _timed_rewind_operation(rewind_timings, 'previous_state'):
            state = container_handle.evaluate(STATE_JS)
        _require_deadline(pre_read_deadline, check_cancel)
        with _timed_rewind_operation(rewind_timings, 'previous_click'):
            _click_table_paginator(previous, container_handle, check_cancel)
            rewind_clicks[0] += 1
        _require_deadline(pre_read_deadline, check_cancel)
        with _timed_rewind_operation(rewind_timings, 'previous_idle'):
            _overlay_wait(page, pre_read_deadline, check_cancel)
        _require_deadline(pre_read_deadline, check_cancel)
        with _timed_rewind_operation(rewind_timings, 'previous_verify'):
            if container_handle.evaluate(STATE_JS) == state:
                raise RuntimeError('Table pagination did not return to the first page')
        return True
    finally:
        if previous_handle is not None:
            _dispose_table_handle(previous_handle)


def _table_previous_rewind(page, container_handle, ordinal, max_page_size, max_pages,
                           pre_read_deadline, capture_deadline, check_cancel,
                           passive_rpc_slots, host_cpu_slots):
    # Sebagian tabel menyimpan halaman terakhir dan hanya menyediakan Prev.
    previous_selector = '.p-paginator-prev:not([disabled]):not(.p-disabled)'
    rewind_started = _diagnostic_clock()
    rewind_clicks = 0
    # Aggregate repeated Previous operations into one bounded event per stage.
    # Large tables resolve the owned control in a single browser round-trip,
    # dispose that result on every path, and retain original Stop/actionability
    # checks, rewind semantics and inclusive timings.
    rewind_timings = {} if max_page_size >= 250 else None
    rewind_clicks = [0]
    try:
        for attempt in range(max_pages):
            with _timed_rewind_operation(rewind_timings, 'previous_stop_check'):
                # Each rewind iteration is its own action boundary: an expired
                # preparation must not authorize another Previous navigation.
                _require_deadline(pre_read_deadline, check_cancel)
            if attempt == 0:
                # Keep main's independently reviewed optional read-only
                # diagnostic. No extra browser RPC when diagnostic is OFF.
                _observe_dom_rpc_delay(
                    container_handle, previous_selector,
                    stage='before_previous_lookup', ordinal=ordinal,
                    max_page_size=max_page_size, capture_deadline=capture_deadline,
                    check_cancel=check_cancel)
                # The optional probe is itself a browser RPC.
                _require_deadline(pre_read_deadline, check_cancel)
            if not _rewind_previous_step(
                    page, container_handle, previous_selector, ordinal, max_page_size,
                    pre_read_deadline, check_cancel, passive_rpc_slots, host_cpu_slots,
                    rewind_timings, rewind_clicks):
                break
        # Preserve main's opt-in diagnostic before the independent final check.
        _require_deadline(pre_read_deadline, check_cancel)
        _observe_dom_rpc_delay(
            container_handle, previous_selector,
            stage='before_previous_limit_lookup', ordinal=ordinal,
            max_page_size=max_page_size, capture_deadline=capture_deadline,
            check_cancel=check_cancel)
        # The optional probe is itself a browser RPC.
        _require_deadline(pre_read_deadline, check_cancel)
        with _timed_existing_rpc('previous_limit_lookup', ordinal, max_page_size,
                                 passive_rpc_slots):
            with _timed_rewind_operation(rewind_timings, 'previous_limit_lookup'):
                if (container_handle.evaluate(OWNED_PREVIOUS_PRESENT_JS, previous_selector)
                        if max_page_size >= 250
                        else container_handle.query_selector(previous_selector)):
                    raise RuntimeError(f'Table reset page limit {max_pages} reached')
        return False
    except _DeadlineExpired:
        return True
    finally:
        if rewind_timings is not None:
            for step, (duration_ms, count) in rewind_timings.items():
                diagnostics.record('table.reset_timing', table_reset_step=step,
                                   form_ordinal=_INITIAL_FORM_ORDINAL.get(),
                                   table_ordinal=ordinal, count=count,
                                   duration_ms=duration_ms)
        _record_large_table_reset('previous_rewind', rewind_started, ordinal, max_page_size,
                                  rewind_clicks[0])


def _prepare_table_capture(page, table, ordinal, max_pages, check_cancel, *, max_page_size, resources,
                           pin_ownership=False, expected_route=None):
    _check_cancel(check_cancel)
    capture_started = time.monotonic()
    # One absolute ceiling governs both phases; each phase gets its own
    # allowance underneath it. Preparation is bounded by the pre-read
    # allowance, so a slow readiness path fails loudly instead of silently
    # consuming the pagination budget it never reached.
    capture_ceiling = capture_started + TABLE_CAPTURE_MAX_SECONDS
    pre_read_deadline = min(capture_ceiling,
                            capture_started + TABLE_PRE_READ_BUDGET_SECONDS)
    capture_deadline = pre_read_deadline
    preparation_expired = False
    passive_rpc_slots = [0]
    host_cpu_slots = {}
    preparation_started = _diagnostic_clock()
    # Owner acquisition and page-size selection are browser work too: an
    # already-exhausted allowance must stop them rather than let them run and
    # be judged afterwards. Disposal of what was acquired stays permitted.
    handle = table.element_handle()
    resources.callback(_dispose_table_handle, handle)
    if _preparation_overran(pre_read_deadline, check_cancel):
        _record_preparation_overrun(preparation_started)
        return None
    # Diagnostics ON and OFF use the same inspected, read-only owner path.
    # Both handles are registered exactly once with the owned ExitStack.
    container_handle = handle.evaluate_handle(
        "e=>e.closest('p-table')||e.closest('.p-datatable')||e.parentElement")
    resources.callback(_dispose_table_handle, container_handle)
    if _preparation_overran(pre_read_deadline, check_cancel):
        _record_preparation_overrun(preparation_started)
        return None
    observer = _InitialLoadingDiagnostics(page, ordinal) if diagnostics.active() else None
    if observer is not None:
        resources.callback(observer.close)
        observer.stage = 'size_action'
    size_started = _diagnostic_clock()
    try:
        maximize_page_size(page, container_handle, max_page_size=max_page_size,
                           deadline=pre_read_deadline, check_cancel=check_cancel,
                           enforce_cap=True)
    except PlaywrightTimeoutError as exc:
        if observer is not None:
            observer.emit('size_idle_timeout', error=exc)
        raise
    except _DeadlineExpired:
        _record_preparation_overrun(preparation_started)
        return None
    finally:
        _record_large_table_reset('size_action', size_started, ordinal, max_page_size, 1)
    if observer is not None:
        observer.emit('size_complete')
    pilot_expired, pilot_absence_proved, pilot_selected, picker_present = _table_pilot_guard(
        container_handle, ordinal, max_page_size, pre_read_deadline, check_cancel,
        passive_rpc_slots, host_cpu_slots, enforce_selected=pin_ownership)
    preparation_expired = pilot_expired
    first_expired = _table_first_page_reset(
        page, container_handle, ordinal, max_page_size, pre_read_deadline,
        check_cancel, observer, pilot_absence_proved)
    preparation_expired = preparation_expired or first_expired
    preparation_expired = preparation_expired or _table_previous_rewind(
        page, container_handle, ordinal, max_page_size, max_pages, pre_read_deadline,
        capture_deadline, check_cancel, passive_rpc_slots, host_cpu_slots)
    # The preparation interval ends before any table snapshot/cursor work.
    # Release request-object references and listeners immediately.
    if observer is not None:
        observer.close()
    _record_large_table_reset('total_pre_read', preparation_started, ordinal, max_page_size, 1)
    # Preparation must succeed inside its own allowance before pagination
    # begins. An expired preparation earns no pagination allowance, and an
    # exhausted absolute ceiling authorizes nothing further. In both cases the
    # table fails loudly as an empty PARTIAL rather than spending unbudgeted
    # browser calls to retain a page it never earned.
    _check_cancel(check_cancel)
    preparation_expired = preparation_expired or time.monotonic() >= pre_read_deadline
    if preparation_expired or time.monotonic() >= capture_ceiling:
        _record_preparation_overrun(preparation_started)
        return None
    return (container_handle, capture_ceiling, passive_rpc_slots, host_cpu_slots,
            pilot_absence_proved, pilot_selected, picker_present, handle)


def _unwrap_pinned_initial(result):
    """Split the pinned initial snapshot from its atomically read route."""
    if isinstance(result, dict) and 'data' in result and 'rows' not in result:
        return result['data'], result.get('href')
    return result, None


def _capture_table_initial(table, container_handle, ordinal, max_page_size,
                           passive_rpc_slots, pilot_absence_proved, pilot_selected,
                           check_cancel, pin_ownership=False, require_picker=False,
                           table_handle=None, expected_href=None):
    first_read_started = _diagnostic_clock()
    href = expected_href
    with _timed_existing_rpc('initial_snapshot', ordinal, max_page_size,
                             passive_rpc_slots):
        if pin_ownership and table_handle is not None:
            if pilot_absence_proved:
                result = table_handle.evaluate(
                    TABLE_PILOT_INITIAL_JS,
                    {'owner': container_handle, 'selected': pilot_selected,
                     'expected_href': expected_href})
            else:
                args = {'owner': container_handle, 'cap': max_page_size,
                        'require_picker': require_picker, 'expected_href': expected_href}
                result = table_handle.evaluate(TABLE_PINNED_INITIAL_JS, args)
            result, href = _unwrap_pinned_initial(result)
        elif pilot_absence_proved:
            result = table.evaluate(TABLE_PILOT_INITIAL_JS,
                                    {'owner': container_handle, 'selected': pilot_selected,
                                     'expected_href': expected_href})
            result, href = _unwrap_pinned_initial(result)
        elif pin_ownership:
            result = table.evaluate(TABLE_PINNED_INITIAL_JS,
                                    {'owner': container_handle, 'cap': max_page_size,
                                     'require_picker': require_picker,
                                     'expected_href': expected_href})
            result, href = _unwrap_pinned_initial(result)
        else:
            result = table.evaluate(TABLE_JS)
    # Like advanced snapshots, an initial snapshot returned after Stop is
    # not accepted or logged as a verified page. No extra browser call.
    _check_cancel(check_cancel)
    first_read_ms = (_diagnostic_clock() - first_read_started) * 1000
    diagnostics.record('table.page_timing', table_page_stage='initial',
                       pages=1, page_rows=len(result['rows']), page_size_cap=max_page_size,
                       duration_ms=first_read_ms, table_dom_ms=first_read_ms)
    return result, first_read_ms, href


def _table_expire(result, stage):
    """Mark the table PARTIAL at a pagination boundary."""
    result['complete'] = False
    result['warning'] = TABLE_CAPTURE_BUDGET_WARNING
    diagnostics.record('table.elapsed_budget', level='WARNING',
                       table_elapsed_stage=stage, pages=result['pages'])


def _capture_table_cursor_turn(cursor, container_handle, result, ordinal, max_page_size,
                               max_pages, passive_rpc_slots, host_cpu_slots,
                               capture_ceiling, cursor_started, capture_deadline, check_cancel):
    page_started = _diagnostic_clock()
    # Host budget measured from cursor creation, not from this dispatch:
    # a queued command can only shorten the renderer deadline.
    remaining_ms = max(0.0, (capture_deadline - cursor_started) * 1000)
    # L3-B's 500-row candidate pays ~15s wall time per browser RPC
    # in operator logs even when renderer work is <250ms. Try to
    # capture an already-updated page in the same owner-bound call.
    # A late state transition falls back to the unchanged poll path.
    use_turn = max_page_size >= 500
    stage = 'cursor_turn' if use_turn else 'cursor_advance'
    embedded_snapshot = None
    with _timed_existing_rpc(stage, ordinal, max_page_size,
                             passive_rpc_slots, host_cpu_slots) as timing:
        advance = cursor.evaluate(
            TABLE_CURSOR_TURN_JS if use_turn else TABLE_CURSOR_ADVANCE_JS,
            {'remaining_ms': remaining_ms,
             # Map the renderer ceiling to the original absolute table
             # ceiling. Passing the raw constant would restart a fresh
             # 1,800 s at cursor creation and let a queued command
             # outlive the host's own ceiling.
             'ceiling_ms': _renderer_ceiling_ms(capture_ceiling, cursor_started),
             'overlay_ms': TABLE_OVERLAY_TIMEOUT_MS,
             'allow': result['pages'] < max_pages})
        if timing is not None and type(advance) is dict:
            timing['renderer_ms'] = advance.get(
                'turn_renderer_ms' if use_turn else 'renderer_ms')
        if use_turn and type(advance) is dict:
            embedded_snapshot = advance.get('snapshot')
            if timing is not None:
                timing['cursor_outcome'] = advance.get('turn_outcome')
    _check_cancel(check_cancel)
    return advance, embedded_snapshot, page_started


def _apply_cursor_outcome(advance, result, max_pages, max_page_size, page_started,
                          capture_deadline):
    status = advance['status']
    if status == 'done':
        # A terminal pagination result must not certify COMPLETE after
        # the host deadline has already expired.
        if time.monotonic() >= capture_deadline:
            result['complete'] = False
            result['warning'] = TABLE_CAPTURE_BUDGET_WARNING
            diagnostics.record('table.elapsed_budget', level='WARNING',
                               table_elapsed_stage='before_next_click',
                               pages=result['pages'])
        return False, None
    if status == 'refused':
        result['complete'] = False
        reason = advance['refusal']
        result['warning'] = ('Repeated table pagination state' if reason == 'repeated_state'
                             else 'Table ownership or uniqueness changed during pagination')
        diagnostics.record('table.identity_refused', level='WARNING',
                           table_identity_reason=reason, pages=result['pages'],
                           page_size_cap=max_page_size,
                           duration_ms=(_diagnostic_clock()-page_started)*1000)
        return False, None
    if status == 'unavailable':
        raise RuntimeError('Unavailable or unsupported pagination control')
    if status == 'page_limit':
        result['complete'] = False
        result['warning'] = f'Table page limit {max_pages} reached'
        return False, None
    if status == 'budget':
        result['complete'] = False
        result['warning'] = TABLE_CAPTURE_BUDGET_WARNING
        diagnostics.record('table.elapsed_budget', level='WARNING',
                           table_elapsed_stage='before_next_click', pages=result['pages'],
                           duration_ms=(_diagnostic_clock()-page_started)*1000)
        return False, None
    if status != 'advanced':
        raise RuntimeError('Unsupported pagination cursor state')
    return True, advance.get('renderer_ms')


def _capture_table_legacy_step(container_handle, result, seen, state, next_selector,
                               max_pages, capture_deadline, check_cancel):
    if not container_handle.query_selector(next_selector):
        # No further page. This is the only remaining COMPLETE exit on the
        # legacy path, so the deadline is checked before accepting it.
        if time.monotonic() >= capture_deadline:
            _table_expire(result, 'before_next_click')
        return False, state, None
    # Do not issue another paginator action after a stalled table exhausts
    # its total budget. Keep captured rows but never certify COMPLETE.
    if time.monotonic() >= capture_deadline:
        result['complete'] = False
        result['warning'] = TABLE_CAPTURE_BUDGET_WARNING
        diagnostics.record('table.elapsed_budget', level='WARNING',
                           table_elapsed_stage='before_next_click',
                           pages=result['pages'])
        return False, state, None
    if result['pages'] >= max_pages:
        result['complete'] = False
        result['warning'] = f'Table page limit {max_pages} reached'
        return False, state, None
    # The legacy path gets the same contract as preparation: the state
    # read, the Next lookup and the click are each preceded by a check.
    if time.monotonic() >= capture_deadline:
        _table_expire(result, 'before_next_click')
        return False, state, None
    state = container_handle.evaluate(STATE_JS)
    if time.monotonic() >= capture_deadline:
        _table_expire(result, 'before_next_click')
        return False, state, None
    if state in seen:
        result['complete'] = False
        result['warning'] = 'Repeated table pagination state'
        return False, state, None
    seen.add(state)
    page_started = _diagnostic_clock()
    if time.monotonic() >= capture_deadline:
        _table_expire(result, 'before_next_click')
        return False, state, page_started
    # The lookup is a browser call in its own right: it must not
    # authorize the click that follows it.
    control = container_handle.query_selector(next_selector)
    if time.monotonic() >= capture_deadline:
        _table_expire(result, 'before_next_click')
        return False, state, page_started
    _click_table_paginator(control, container_handle, check_cancel)
    return True, state, page_started


def _poll_unchanged(cursor, container_handle, state, ordinal, max_page_size,
                    passive_rpc_slots):
    if cursor is not None:
        with _timed_existing_rpc('cursor_poll', ordinal, max_page_size,
                                 passive_rpc_slots):
            return not cursor.evaluate(TABLE_CURSOR_POLL_JS)
    return container_handle.evaluate(STATE_JS) == state


def _poll_expired(result, page_started, click_ms, poll_started, capture_deadline):
    result['complete'] = False
    expired = time.monotonic() >= capture_deadline
    result['warning'] = (TABLE_CAPTURE_BUDGET_WARNING
                         if expired else 'Table pagination did not advance')
    if expired:
        diagnostics.record('table.elapsed_budget', level='WARNING',
                           table_elapsed_stage='state_poll',
                           pages=result['pages'],
                           duration_ms=(_diagnostic_clock()-page_started)*1000,
                           table_click_ms=click_ms,
                           table_poll_ms=(_diagnostic_clock()-poll_started)*1000)


def _capture_table_poll(page, cursor, container_handle, state, result, ordinal,
                        max_page_size, passive_rpc_slots, capture_deadline, page_started,
                        poll_started, click_ms, check_cancel, embedded_snapshot):
    deadline = min(time.monotonic() + 30, capture_deadline)
    try:
        # A bundled snapshot is issued only after the original state
        # changed. Otherwise the legacy Python poll remains authoritative.
        while embedded_snapshot is None:
            _check_cancel(check_cancel)
            # The deadline is checked before the poll RPC is dispatched,
            # not only after it returns.
            if time.monotonic() >= deadline:
                _poll_expired(result, page_started, click_ms, poll_started, capture_deadline)
                break
            # Wait in the renderer for the state to change. This replaces a
            # blind 120 ms sleep plus a round trip, which cost ~250 RPCs on
            # a 30 s page; the burst is what the portal's WAF reacted to.
            slice_ms = max(1, min(TABLE_POLL_SLICE_MS,
                                  int((capture_deadline - time.monotonic()) * 1000)))
            try:
                _wait_for_advance(page, cursor, container_handle, state, slice_ms)
            except PlaywrightTimeoutError:
                # The slice elapsed without a change; re-check Stop and the
                # polling deadline before waiting again.
                continue
            # Advancement is proven, so only the capture allowance may
            # reject it: a slow but successful poll stays valid.
            try:
                if not _bounded_rpc(
                        capture_deadline, capture_deadline, check_cancel,
                        lambda: _poll_unchanged(cursor, container_handle, state, ordinal,
                                                max_page_size, passive_rpc_slots)):
                    break
            except _DeadlineExpired:
                _poll_expired(result, page_started, click_ms, poll_started, capture_deadline)
                break
    except PlaywrightTimeoutError as error:
        _check_cancel(check_cancel)
        result['complete'] = False
        result['warning'] = 'Table state read timed out after pagination'
        diagnostics.record('table.state_read_failed', level='WARNING',
                           table_state_stage='poll', pages=result['pages'],
                           page_size_cap=max_page_size,
                           duration_ms=(_diagnostic_clock() - page_started) * 1000,
                           table_click_ms=click_ms,
                           table_poll_ms=(_diagnostic_clock() - poll_started) * 1000,
                           error=error)
        return False, 0.0
    if not result['complete']:
        return False, 0.0
    return True, (_diagnostic_clock() - poll_started) * 1000


def _capture_table_idle(page, cursor, result, capture_deadline, check_cancel):
    idle_started = _diagnostic_clock()
    if cursor is None:
        try:
            _overlay_wait(page, capture_deadline, check_cancel)
        except _DeadlineExpired:
            _table_expire(result, 'before_dom_read')
            return False, 0.0
    return True, (_diagnostic_clock() - idle_started) * 1000


def _capture_table_snapshot_rpc(container_handle, cursor, ordinal, max_page_size,
                                passive_rpc_slots, host_cpu_slots):
    with _timed_existing_rpc('cursor_snapshot', ordinal, max_page_size,
                             passive_rpc_slots, host_cpu_slots) as timing:
        snapshot = container_handle.evaluate(TABLE_VERIFIED_JS, cursor)
        if timing is not None and type(snapshot) is dict:
            timing['renderer_ms'] = snapshot.get('renderer_ms')
            timing['snapshot_outcome'] = _snapshot_diagnostic_outcome(snapshot)
    return snapshot


def _capture_table_read_snapshot(container_handle, table, cursor, ordinal, max_page_size,
                                 passive_rpc_slots, host_cpu_slots, capture_deadline,
                                 check_cancel, embedded_snapshot, result, page_started,
                                 click_ms, poll_ms, idle_ms):
    verify_ms = 0.0  # Verification is part of the atomic DOM read.
    dom_started = _diagnostic_clock()
    try:
        # ElementHandle is pinned to the inspected owner, so a replaced
        # table cannot make its original Locator wait for 10 seconds.
        if embedded_snapshot is not None:
            # Same exact owner/snapshot verification JS was invoked by the
            # cursor turn. Stop and remaining deadline are checked above.
            snapshot = embedded_snapshot
        else:
            snapshot = _capture_table_snapshot_rpc(
                container_handle, cursor, ordinal, max_page_size,
                passive_rpc_slots, host_cpu_slots)
        while cursor is not None:
            _check_cancel(check_cancel)
            if time.monotonic() >= capture_deadline:
                snapshot = {'budget': True}
                break
            if snapshot.get('idle_timeout'):
                raise PlaywrightTimeoutError('Owned table loading readiness deadline exceeded')
            if not snapshot.get('pending'):
                break
            snapshot = _capture_table_snapshot_rpc(
                container_handle, cursor, ordinal, max_page_size,
                passive_rpc_slots, host_cpu_slots)
    except PlaywrightTimeoutError as error:
        # A post-dispatch read timeout retains only previously verified
        # rows as PARTIAL; no retry, promotion, or guessed current page.
        _check_cancel(check_cancel)
        result['complete'] = False
        result['warning'] = 'Table DOM read timed out after pagination'
        # Locator.evaluate's timeout can expire before TABLE_JS even runs.
        # Probe only attachment after failure; never use this as capture proof.
        failed_dom_ms = (_diagnostic_clock() - dom_started) * 1000
        failed_page_ms = (_diagnostic_clock() - page_started) * 1000
        locator_state = 'unavailable'
        try:
            table.wait_for(state='attached', timeout=1000)
            locator_state = 'attached'
        except PlaywrightTimeoutError:
            locator_state = 'not_attached'
        except Exception:
            # Optional evidence must not replace the original table failure.
            locator_state = 'unavailable'
        _check_cancel(check_cancel)
        diagnostics.record('table.dom_read_failed', level='WARNING',
                           table_dom_stage='post_pagination', pages=result['pages'],
                           table_locator_state=locator_state,
                           page_size_cap=max_page_size,
                           duration_ms=failed_page_ms,
                           table_click_ms=click_ms, table_poll_ms=poll_ms,
                           table_idle_ms=idle_ms, table_verify_ms=verify_ms,
                           table_dom_ms=failed_dom_ms,
                           error=error)
        return False, None, (_diagnostic_clock() - dom_started) * 1000, verify_ms
    dom_ms = (_diagnostic_clock() - dom_started) * 1000
    _check_cancel(check_cancel)
    return True, snapshot, dom_ms, verify_ms


def _snapshot_precheck(result, snapshot, cursor, seen, max_page_size, capture_deadline,
                       page_started, click_ms, poll_ms, idle_ms, dom_ms, check_cancel):
    if snapshot and snapshot.get('budget'):
        result['complete'] = False
        result['warning'] = TABLE_CAPTURE_BUDGET_WARNING
        diagnostics.record('table.elapsed_budget', level='WARNING',
                           table_elapsed_stage='before_dom_read', pages=result['pages'],
                           duration_ms=(_diagnostic_clock()-page_started)*1000,
                           table_click_ms=click_ms, table_poll_ms=poll_ms,
                           table_idle_ms=idle_ms, table_dom_ms=dom_ms)
        return False, None
    if snapshot is None or 'refusal' in snapshot:
        result['complete'] = False
        reason = snapshot.get('refusal', 'owner_changed') if snapshot else 'owner_changed'
        result['warning'] = 'Table ownership or uniqueness changed during pagination'
        diagnostics.record('table.identity_refused', level='WARNING',
                           table_identity_reason=reason, pages=result['pages'],
                           page_size_cap=max_page_size, duration_ms=(_diagnostic_clock()-page_started)*1000)
        return False, None
    if cursor is None and snapshot['state'] in seen:
        result['complete'] = False
        result['warning'] = 'Repeated table pagination state'
        diagnostics.record('table.identity_refused', level='WARNING',
                           table_identity_reason='repeated_state', pages=result['pages'],
                           page_size_cap=max_page_size, duration_ms=(_diagnostic_clock()-page_started)*1000)
        return False, None
    data = json.loads(snapshot['packed']) if cursor is not None else snapshot['data']
    if any(data.get(key) != result.get(key) for key in ('headers', 'group')):
        result['complete'] = False
        result['warning'] = 'Table identity changed during pagination'
        diagnostics.record('table.identity_refused', level='WARNING',
                           table_identity_reason='metadata_changed', pages=result['pages'],
                           page_size_cap=max_page_size, duration_ms=(_diagnostic_clock()-page_started)*1000)
        return False, None
    _check_cancel(check_cancel)
    # Applies to both pagination implementations: a late snapshot on the
    # legacy path must not append rows or earn another allowance either.
    if time.monotonic() >= capture_deadline:
        # A timely browser snapshot may arrive or finish decoding late.
        # Keep only prior verified rows; never grant COMPLETE from it.
        result['complete'] = False
        result['warning'] = TABLE_CAPTURE_BUDGET_WARNING
        diagnostics.record('table.elapsed_budget', level='WARNING',
                           table_elapsed_stage='before_dom_read', pages=result['pages'],
                           duration_ms=(_diagnostic_clock()-page_started)*1000,
                           table_click_ms=click_ms, table_poll_ms=poll_ms,
                           table_idle_ms=idle_ms, table_dom_ms=dom_ms)
        return False, None
    return True, data


def _merge_table_snapshot(result, data):
    result['rows'].extend(data['rows'])
    if 'body_spans' in result:
        if (any(data.get(key) != result.get(key) for key in ('source_structure', 'headers', 'group'))
                or not isinstance(data.get('body_spans'), list)
                or not isinstance(data.get('body_rowspans'), list)):
            result['complete'] = False
            result['warning'] = 'Table structural identity changed during pagination'
        else:
            result['body_spans'].extend(data['body_spans'])
            result['body_rowspans'].extend(data['body_rowspans'])
    result['footer'] = data.get('footer', [])
    result['footer_spans'] = data.get('footer_spans', [])
    result['pages'] += 1


def _capture_table_page_timing(result, data, max_page_size, capture_ceiling, capture_deadline,
                               page_started, click_ms, poll_ms, idle_ms, verify_ms, dom_ms,
                               advance_renderer_ms, snapshot, cursor):
    # A verified page earns the next page's bounded allowance. The host
    # deadline therefore scales with proven progress instead of truncating
    # a legitimately large grid at a flat per-table budget. It never
    # shortens, never passes the hard ceiling, and a stalled page (no
    # verified page) earns nothing and still expires loudly.
    # Adaptive allowance: grant twice the duration this page actually
    # took, floored at TABLE_CAPTURE_PAGE_BUDGET_SECONDS. Live page cost
    # swings widely on the same 500-row grid (62.7 s on build 2037771,
    # 173.9 s on cb37e3b: 70.9 s click + 103.0 s DOM read), so a fixed
    # constant keeps needing bumps. Tracking measured cost self-tunes
    # while the ceiling still bounds total time and a stalled page
    # (which never reaches here) still earns nothing.
    page_seconds = _diagnostic_clock() - page_started
    capture_deadline = min(
        capture_ceiling,
        max(capture_deadline,
            time.monotonic() + max(TABLE_CAPTURE_PAGE_BUDGET_SECONDS,
                                   2 * page_seconds)))
    diagnostics.record('table.page_timing', table_page_stage='advanced',
                       pages=result['pages'], page_rows=len(data['rows']),
                       page_size_cap=max_page_size, duration_ms=(_diagnostic_clock()-page_started)*1000,
                       table_click_ms=click_ms, table_poll_ms=poll_ms,
                       table_idle_ms=idle_ms, table_verify_ms=verify_ms, table_dom_ms=dom_ms,
                       table_advance_renderer_ms=advance_renderer_ms,
                       table_dom_renderer_ms=snapshot.get('renderer_ms') if cursor is not None else None)
    return capture_deadline


def _finalize_table_result(result, container_handle, capture_deadline, check_cancel):
    # Cocokkan baris isi dengan jumlah yang dinyatakan aplikasi bila tersedia.
    # The source-total check is a finalization RPC. It is skipped entirely once
    # the pagination deadline has already expired, and every step is guarded so
    # a lookup or text read that overruns cannot certify the table COMPLETE.
    # A table that is PARTIAL for an unrelated reason still gets the check.
    if time.monotonic() < capture_deadline:
        try:
            _require_deadline(capture_deadline, check_cancel)
            total_element = container_handle.query_selector('.p-paginator-current')
            # The lookup itself can overrun, whether or not it found anything:
            # a negative result must not be read as "nothing to verify".
            _require_deadline(capture_deadline, check_cancel)
            if total_element:
                match = re.search(r'(?:dari|of)\s+([0-9.,]+)',
                                  total_element.inner_text(), re.I)
                _require_deadline(capture_deadline, check_cancel)
                if match:
                    result['source_total'] = int(re.sub(r'[^0-9]', '', match.group(1)))
                    if len(result['rows']) != result['source_total']:
                        result['complete'] = False
                        result.setdefault('warning', f"Source count {result['source_total']} != captured rows {len(result['rows'])}")
        except _DeadlineExpired:
            # Finalization overran: keep the verified rows, never certify.
            result['complete'] = False
            result['warning'] = TABLE_CAPTURE_BUDGET_WARNING
            diagnostics.record('table.elapsed_budget', level='WARNING',
                               table_elapsed_stage='finalization',
                               pages=result['pages'])
    # Total sumber sering ada di tfoot; masukkan sekali setelah paginasi selesai.
    result['body_row_count'] = len(result['rows'])
    result['rows'].extend(result.get('footer', []))
    return result


def _capture_table_prepare_cursor(container_handle, result, ordinal, max_page_size,
                                  passive_rpc_slots, resources, capture_deadline, check_cancel,
                                  *, pin_ownership=False, table=None, table_handle=None,
                                  href=None):
    cursor = None
    cursor_started = 0.0
    if (max_page_size >= 250 or pin_ownership) and result['complete']:
        # No cursor is created when the initial snapshot already failed its
        # deadline: the extra browser RPC would buy nothing.
        # Production detail capture creates the cursor even on a single-page
        # grid, because a Next control can appear after the initial probe and
        # an unpinned legacy Next would lose the route guard. The cursor pins
        # the inspected table handle that produced the first snapshot; a
        # detached or re-owned handle refuses instead of selecting another
        # same-header sibling.
        _check_cancel(check_cancel)
        pinned_table = table_handle if pin_ownership and table_handle is not None else (
            table.element_handle() if pin_ownership and table is not None else None)
        with _timed_existing_rpc('cursor_init', ordinal, max_page_size,
                                 passive_rpc_slots):
            cursor = container_handle.evaluate_handle(
                TABLE_CURSOR_INIT_JS, {'table': pinned_table, 'href': href})
        resources.callback(_dispose_table_handle, cursor)
        # Creation is itself a synchronous RPC that can overrun. The renderer
        # deadline is mapped from the instant the cursor actually exists, not
        # from before the dispatch, so a delayed creation cannot shift the
        # renderer's deadline later than the host's.
        cursor_started = time.monotonic()
        if cursor_started >= capture_deadline:
            result['complete'] = False
            result['warning'] = TABLE_CAPTURE_BUDGET_WARNING
            diagnostics.record('table.elapsed_budget', level='WARNING',
                               table_elapsed_stage='before_next_click',
                               pages=result['pages'])
    return cursor, cursor_started


def _capture_table_accept_page(page, table, cursor, container_handle, state, result, ordinal,
                               max_page_size, passive_rpc_slots, host_cpu_slots,
                               capture_ceiling, capture_deadline, page_started, click_ms,
                               poll_ms, embedded_snapshot, advance_renderer_ms, seen,
                               check_cancel):
    idle_ok, idle_ms = _capture_table_idle(page, cursor, result, capture_deadline, check_cancel)
    if not idle_ok:
        return False, capture_deadline
    read_ok, snapshot, dom_ms, verify_ms = _capture_table_read_snapshot(
        container_handle, table, cursor, ordinal, max_page_size, passive_rpc_slots,
        host_cpu_slots, capture_deadline, check_cancel, embedded_snapshot, result,
        page_started, click_ms, poll_ms, idle_ms)
    if not read_ok:
        return False, capture_deadline
    accepted, data = _snapshot_precheck(
        result, snapshot, cursor, seen, max_page_size, capture_deadline, page_started,
        click_ms, poll_ms, idle_ms, dom_ms, check_cancel)
    if not accepted:
        return False, capture_deadline
    _merge_table_snapshot(result, data)
    if result['complete']:
        capture_deadline = _capture_table_page_timing(
            result, data, max_page_size, capture_ceiling, capture_deadline, page_started,
            click_ms, poll_ms, idle_ms, verify_ms, dom_ms, advance_renderer_ms,
            snapshot, cursor)
    return result['complete'], capture_deadline


def _capture_table_notify_progress(result, on_page_progress, check_cancel):
    if not result['complete'] or on_page_progress is None:
        return
    _check_cancel(check_cancel)
    on_page_progress(result)


def _capture_table_apply_initial_budget(result, capture_deadline, first_read_ms):
    if time.monotonic() < capture_deadline:
        return
    # The pagination allowance covers the initial snapshot. A snapshot that
    # finished after it cannot certify even a single-page table COMPLETE,
    # so the deadline is applied before the result is accepted.
    result['complete'] = False
    result['warning'] = TABLE_CAPTURE_BUDGET_WARNING
    diagnostics.record('table.elapsed_budget', level='WARNING',
                       table_elapsed_stage='before_next_click', pages=1,
                       duration_ms=first_read_ms)


def _capture_table(page, table, ordinal, max_pages, check_cancel, *, max_page_size, resources,
                   on_page_progress=None, pin_ownership=False, expected_route=None):
    prepared = _prepare_table_capture(
        page, table, ordinal, max_pages, check_cancel, max_page_size=max_page_size, resources=resources,
        pin_ownership=pin_ownership)
    if prepared is None:
        return _empty_partial_table(ordinal)
    (container_handle, capture_ceiling, passive_rpc_slots, host_cpu_slots,
     pilot_absence_proved, pilot_selected, picker_present, table_handle) = prepared
    capture_deadline = min(capture_ceiling,
                           time.monotonic() + TABLE_CAPTURE_BUDGET_SECONDS)
    result, first_read_ms, initial_href = _capture_table_initial(
        table, container_handle, ordinal, max_page_size, passive_rpc_slots,
        pilot_absence_proved, pilot_selected, check_cancel, pin_ownership=pin_ownership,
        require_picker=picker_present, table_handle=table_handle,
        expected_href=expected_route)
    result.update(name=f'Tabel {ordinal}', pages=1, complete=True)
    _capture_table_apply_initial_budget(result, capture_deadline, first_read_ms)
    next_selector = '.p-paginator-next:not([disabled]):not(.p-disabled)'
    seen = set()
    # Only read on the legacy path; the cursor path carries its own state.
    state = None
    # Only meaningful when a cursor exists; set immediately before creation.
    cursor, cursor_started = _capture_table_prepare_cursor(
        container_handle, result, ordinal, max_page_size, passive_rpc_slots,
        resources, capture_deadline, check_cancel, pin_ownership=pin_ownership,
        table=table, table_handle=table_handle, href=initial_href)
    _capture_table_notify_progress(result, on_page_progress, check_cancel)
    while True:
        _check_cancel(check_cancel)
        if not result['complete']:
            # The initial snapshot already failed the pagination allowance;
            # its diagnostic was recorded once when the result was rejected.
            break
        advance_renderer_ms = None
        embedded_snapshot = None
        if cursor is not None:
            advance, embedded_snapshot, page_started = _capture_table_cursor_turn(
                cursor, container_handle, result, ordinal, max_page_size, max_pages,
                passive_rpc_slots, host_cpu_slots, capture_ceiling, cursor_started,
                capture_deadline, check_cancel)
            continue_loop, advance_renderer_ms = _apply_cursor_outcome(
                advance, result, max_pages, max_page_size, page_started, capture_deadline)
            if not continue_loop:
                break
        else:
            proceed, state, page_started = _capture_table_legacy_step(
                container_handle, result, seen, state, next_selector, max_pages,
                capture_deadline, check_cancel)
            if not proceed:
                break
        poll_started = _diagnostic_clock()
        # On the bundled 500-row path this click time includes the browser's
        # atomic snapshot when it fits in the same call, not just the click.
        click_ms = (poll_started - page_started) * 1000
        complete, poll_ms = _capture_table_poll(
            page, cursor, container_handle, state, result, ordinal, max_page_size,
            passive_rpc_slots, capture_deadline, page_started, poll_started, click_ms,
            check_cancel, embedded_snapshot)
        if not complete:
            break
        accepted, capture_deadline = _capture_table_accept_page(
            page, table, cursor, container_handle, state, result, ordinal, max_page_size,
            passive_rpc_slots, host_cpu_slots, capture_ceiling, capture_deadline,
            page_started, click_ms, poll_ms, embedded_snapshot, advance_renderer_ms,
            seen, check_cancel)
        if not accepted:
            break
        _capture_table_notify_progress(result, on_page_progress, check_cancel)
        _pace_between_pages(page, capture_deadline, check_cancel)
    return _finalize_table_result(result, container_handle, capture_deadline, check_cancel)


def _list_paginator(container, selector):
    button = container.query_selector(selector)
    if button is None:
        return None
    enabled = button.evaluate("""(e, owner) => {
        const actual=e.closest('p-table')||e.closest('.p-datatable')||e.parentElement;
        return e.isConnected && actual===owner && !!e.getClientRects().length &&
            !e.closest(':disabled,[disabled],.p-disabled,[aria-disabled="true"],[hidden],[aria-hidden="true"]') &&
            !['hidden','collapse'].includes(getComputedStyle(e).visibility);
    }""", container)
    if enabled is not True:
        button.dispose()
        return None
    return button


DETAIL_READY_TIMEOUT = 30
# Live corporate Induk tab control reads stalled ~123 s; keep one bounded
# per-tab deadline for eligibility, caption, click and panel readiness.
DETAIL_PANEL_TIMEOUT = 180
_PPN_FORMS = {'INDUK', 'A1', 'A2', 'B1', 'B2', 'B3', 'C'}


PANEL_TIMEOUT_JS = r"""(view, panelId) => {
    const doc = view.ownerDocument;
    const controlled = Boolean(panelId);
    const result = {panel_controlled: controlled,
        tab_views: doc.querySelectorAll('.main-content .p-tabview').length};
    let matches;
    if (controlled) {
        const selector = '#' + CSS.escape(panelId);
        matches = view.querySelectorAll(selector);
        result.document_panel_matches = doc.querySelectorAll(selector).length;
    } else {
        matches = view.querySelectorAll(':scope > .p-tabview-panels > .p-tabview-panel:not([hidden]), :scope > .p-tabview-panels > p-tabpanel > .p-tabview-panel:not([hidden])');
    }
    matches = [...matches].filter(panel => panel.closest('.p-tabview') === view);
    result.panel_matches = matches.length;
    const tabs = [...view.querySelectorAll('.p-tabview-nav a')].filter(tab =>
        tab.closest('.p-tabview') === view && (controlled ?
            tab.getAttribute('aria-controls') === panelId : tab.getAttribute('aria-selected') === 'true'));
    const selected = tabs.length === 1 ? tabs[0].getAttribute('aria-selected') : null;
    result.tab_state = selected === 'true' ? 'selected' : selected === 'false' ? 'unselected' : 'unknown';
    if (!matches.length) {
        result.panel_state = controlled && result.document_panel_matches ? 'outside_view' : 'missing';
    } else if (matches.length > 1) {
        result.panel_state = 'ambiguous';
    } else {
        const style = getComputedStyle(matches[0]);
        const box = matches[0].getBoundingClientRect();
        result.panel_state = !['hidden', 'collapse'].includes(style.visibility) &&
            box.width > 0 && box.height > 0 ? 'visible' : 'hidden';
    }
    return result;
}"""


def _record_panel_timeout(view, panel_id, duration_ms):
    # A snapshot is evidence after exhaustion, never permission to capture a
    # hidden/foreign panel. Keep the original timeout even if this read fails.
    fields = {'panel_state': 'unavailable', 'panel_controlled': bool(panel_id)}
    try:
        snapshot = view.evaluate(PANEL_TIMEOUT_JS, panel_id, timeout=1000)
        if type(snapshot) is dict:
            fields.update({key: snapshot[key] for key in (
                'panel_state', 'tab_state', 'panel_matches', 'document_panel_matches', 'tab_views'
            ) if key in snapshot})
    except Exception as exc:
        fields.update(probe_failure='evaluation_error', error=exc)
    diagnostics.record('capture.panel_timeout', level='WARNING',
                       duration_ms=duration_ms, **fields)


def _read_tab_control(read, check_cancel, deadline):
    """Bound one tab-control read to a slice of the shared tab deadline.

    Playwright's locator-evaluation timeout bounds locator resolution, not JS
    execution. A successful result that arrives after the deadline is therefore
    rejected before the caller may use it.
    """
    message = 'Timeout waiting for tab control: readiness deadline exhausted'
    while True:
        _check_cancel(check_cancel)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise PlaywrightTimeoutError(message)
        timeout = min(1000, max(1, int(remaining * 1000)))
        try:
            result = read(timeout)
        except PlaywrightTimeoutError:
            if time.monotonic() >= deadline:
                _check_cancel(check_cancel)
                raise
            continue
        _check_cancel(check_cancel)
        if time.monotonic() >= deadline:
            raise PlaywrightTimeoutError(message)
        return result


def _click_tab_control(tab, caption, check_cancel, deadline):
    """Resolve a validated tab element, then dispatch exactly one click."""
    message = 'Timeout waiting for tab click: readiness deadline exhausted'
    while True:
        _check_cancel(check_cancel)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise PlaywrightTimeoutError(message)
        timeout = min(1000, max(1, int(remaining * 1000)))
        try:
            handle = tab.element_handle(timeout=timeout)
        except PlaywrightTimeoutError:
            if time.monotonic() >= deadline:
                _check_cancel(check_cancel)
                raise PlaywrightTimeoutError(message) from None
            continue
        if handle is None:
            _check_cancel(check_cancel)
            if time.monotonic() >= deadline:
                raise PlaywrightTimeoutError(message)
            continue
        try:
            _check_cancel(check_cancel)
            if time.monotonic() >= deadline:
                raise PlaywrightTimeoutError(message)
            clicked = handle.evaluate('''(e, expected) => {
                if (!e.isConnected || e.getAttribute('role') !== 'tab' ||
                    e.getAttribute('aria-disabled') === 'true' ||
                    e.closest('li')?.classList.contains('p-disabled') ||
                    (e.innerText || '').trim() !== expected) return false;
                e.click();
                return true;
            }''', caption)
        finally:
            try:
                handle.dispose()
            except Exception:  # nosec B110 - Owned cleanup must not replace Stop or the original failure.
                pass
        _check_cancel(check_cancel)
        if time.monotonic() >= deadline:
            raise PlaywrightTimeoutError(message)
        if clicked:
            return


def _wait_tab_overlay(page, deadline, check_cancel):
    """Keep the overlay authoritative while honoring the shared tab deadline."""
    message = 'Timeout waiting for tab overlay: readiness deadline exhausted'
    while True:
        _check_cancel(check_cancel)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise PlaywrightTimeoutError(message)
        timeout = min(1000, max(1, int(remaining * 1000)))
        try:
            wait_idle(page, timeout_ms=timeout, settle=False)
        except PlaywrightTimeoutError:
            if time.monotonic() >= deadline:
                _check_cancel(check_cancel)
                raise PlaywrightTimeoutError(message) from None
            continue
        _check_cancel(check_cancel)
        if time.monotonic() >= deadline:
            raise PlaywrightTimeoutError(message)
        return


def _wait_tab_panel(view, tab, caption, check_cancel, *, initial_panel_id=None, deadline=None):
    """Follow a changing control binding without extending the tab budget."""
    started = time.monotonic()
    if deadline is None:
        deadline = started + DETAIL_PANEL_TIMEOUT
    panel_id = initial_panel_id
    controlled = initial_panel_id is not None

    def read_timeout():
        # A busy Induk can take more than 100 ms to resolve a locator. Give
        # each read a bounded slice of the SAME deadline, with Stop between
        # reads; never pass zero (which disables Playwright's timeout).
        _check_cancel(check_cancel)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise PlaywrightTimeoutError('Timeout waiting for tab panel: readiness deadline exhausted')
        return min(1000, max(1, int(remaining * 1000)))

    while True:
        _check_cancel(check_cancel)
        try:
            if tab.inner_text(timeout=read_timeout()).strip() != caption:
                raise RuntimeError('Tab identity changed while waiting for its panel')
            current_id = tab.get_attribute('aria-controls', timeout=read_timeout())
            if controlled and not current_id:
                # A rebinding gap must never authorize the previous form.
                raise PlaywrightTimeoutError('Controlled tab has no current panel binding')
            panel_id = current_id
            if panel_id:
                controlled = True
                panel = view.locator('[id=' + repr(panel_id) + ']')
            else:
                panel = view.locator(':scope > .p-tabview-panels > .p-tabview-panel:not([hidden]):visible, :scope > .p-tabview-panels > p-tabpanel > .p-tabview-panel:not([hidden]):visible')
            panel.wait_for(state='visible', timeout=read_timeout())
            _check_cancel(check_cancel)
            owner = view.element_handle(timeout=read_timeout())
            try:
                belongs = '(e, owner) => e.isConnected && owner.isConnected && e.closest(".p-tabview") === owner'
                if not panel.evaluate(belongs, owner, timeout=read_timeout()):
                    raise PlaywrightTimeoutError('Controlled panel is outside its owning tab view')
                # nth() is live: validate its caption, owner and binding together
                # after readiness so a reordered tab cannot relabel this panel.
                if not tab.evaluate('''(e, expected) => e.isConnected && expected.owner.isConnected &&
                        e.closest('.p-tabview') === expected.owner &&
                        e.innerText.trim() === expected.caption &&
                        e.getAttribute('aria-controls') === expected.panel_id''',
                        {'owner': owner, 'caption': caption, 'panel_id': panel_id}, timeout=read_timeout()):
                    raise PlaywrightTimeoutError('Tab identity or panel binding did not stabilize')
            finally:
                owner.dispose()
            read_timeout()  # A successful final read must not outlive the budget.
            return panel
        except PlaywrightTimeoutError:
            if time.monotonic() >= deadline:
                _check_cancel(check_cancel)
                _record_panel_timeout(view, panel_id, (time.monotonic() - started) * 1000)
                raise


def _ppn_catalog_ready(page, check_cancel=None):
    # Tab visibility is value-free readiness evidence. Initial Angular shells
    # can expose default zero fields before the return's appendices appear.
    deadline = time.monotonic() + DETAIL_READY_TIMEOUT
    while True:
        _check_cancel(check_cancel)
        view = page.locator('.main-content .p-tabview').first
        if view.count():
            names = view.evaluate(r"""view => [...view.querySelectorAll('.p-tabview-nav a[role=tab]')]
                .filter(e=>e.closest('.p-tabview')===view && e.getClientRects().length &&
                    !e.closest('[disabled],.p-disabled,[aria-disabled="true"],[hidden],[aria-hidden="true"]'))
                .map(e=>(e.textContent||'').trim().toUpperCase().replace(/[-\s]/g,''))""")
            if len(names) == len(_PPN_FORMS) and set(names) == _PPN_FORMS:
                return True
        if time.monotonic() >= deadline:
            return False
        page.wait_for_timeout(100)


def _informational_endpoint(url):
    """Map only the exact reviewed lookup to its fixed diagnostic role."""
    from coretax_json import CORPORATE_TIN_LOOKUP_URL
    return 'getinfotin' if url == CORPORATE_TIN_LOOKUP_URL else 'other'


def _record_informational_failures(decoded):
    """Name a portal-side informational rejection instead of swallowing it.

    An optional prefill endpoint answering 400 is not a capture failure and
    must not change eligibility, but it is not nothing either: the adapter
    already marks the event ``informational_failure`` and no consumer read it,
    so a COMPLETE record reached the operator with no hint the portal had
    refused a lookup. Fixed enums only -- never the URL, status text or body.
    """
    provenance = decoded.get('provenance')
    if not isinstance(provenance, dict):
        return
    events = provenance.get('events', [])
    if not isinstance(events, list):
        return
    for event in events:
        if not isinstance(event, dict) or event.get('informational_failure') is not True:
            continue
        diagnostics.record('corporate.informational_failure', level='WARNING',
                           informational_endpoint=_informational_endpoint(event.get('url')),
                           informational_status='http_400')


def _capture_failure_message(error):
    """Fixed categories only; never inspect an exception's private message."""
    if isinstance(error, PlaywrightTimeoutError):
        return 'capture_timeout'
    if isinstance(error, JsonSafetyError):
        return 'capture_safety_refusal'
    return 'capture_failed'


def _corporate_contract_complete(*, forms, decoded):
    """D: presence is not completeness.

    An unreviewed build can satisfy the structural probe -- a form root and a
    few fields exist -- while projecting fewer sections than the observed forms
    declare. That is a fail-open: the record is marked complete and carries
    less than the DOM fallback would have.

    ``decoded['sections']`` is published one-to-one from the observed forms, so
    section presence alone proves nothing. The projection ledger
    (``provenance['projections']``) is what records which forms were actually
    projected. A declared form is owed either a ledger entry or a section that
    already carries reviewed content (fields/tables); an empty leaf is exactly
    the narrower record this refuses. The Induk floor stays: a projection that
    bound no value at all is not a complete record.
    """
    sections = [s for s in ((decoded or {}).get('sections') or []) if isinstance(s, dict)]
    by_name = {s.get('name'): s for s in sections}
    ledger = ((decoded or {}).get('provenance') or {}).get('projections') or []
    projected = {entry.get('form') for entry in ledger if isinstance(entry, dict)}
    # Disabled tabs bind nothing, and L10-B/L10-D are never displayed, so
    # neither can be part of what the projection owes the record.
    excluded = {'L10-B', 'L10-D'}
    declared = {f.get('name') for f in (forms or [])
                if isinstance(f, dict) and f.get('name')
                and not f.get('disabled') and f.get('name') not in excluded}
    if not declared:
        return False
    for name in declared:
        section = by_name.get(name)
        if section is None:
            return False
        if name in projected:
            continue
        # An evidence leaf that already carries reviewed content was projected
        # by an older path; an empty leaf is the fail-open.
        if section.get('fields') or section.get('tables'):
            continue
        return False
    induk = by_name.get('Induk')
    if induk is None:
        return False
    return any(isinstance(f, dict) and f.get('value') not in (None, '')
               for f in (induk.get('fields') or []))


def _corporate_projection_containers_valid(decoded):
    """Reject malformed projection DTO containers before either old gate reads them.

    Missing optional ledgers remain valid for legacy evidence paths; enabled
    L6 independently requires its reviewed report. No source or coverage
    decision is granted by this shape check.
    """
    if not isinstance(decoded, dict) or not isinstance(decoded.get('sections'), list):
        return False
    provenance = decoded.get('provenance')
    if not isinstance(provenance, dict):
        return False
    reports = provenance.get('projections', [])
    events = provenance.get('events', [])
    if (not isinstance(reports, list) or not isinstance(events, list)
            or any(not isinstance(report, dict) or not isinstance(report.get('form'), str)
                   for report in reports)):
        return False
    for section in decoded['sections']:
        if not isinstance(section, dict) or not isinstance(section.get('name'), str):
            return False
        fields, tables = section.get('fields', []), section.get('tables', [])
        if (not isinstance(fields, list) or not isinstance(tables, list)
                or any(not isinstance(field, dict) for field in fields)
                or any(not isinstance(table, dict) or not isinstance(table.get('headers', []), list)
                       for table in tables)):
            return False
    return True


def _reviewed_corporate_field_contracts_complete(*, forms, decoded):
    """Per-form checks; production additionally requires the closed registry.

    Isolated form fixtures may exercise a contract without projecting Induk.
    """
    enabled = [form['name'] for form in forms or ()
               if isinstance(form, dict) and not form.get('disabled')
               and (form.get('name') in ('L6', 'L10-A', 'L3', 'L4', 'L9', 'L11-A', 'L7', 'L8', 'L11-C', 'L10-C', 'L2', 'L1-A', 'L1-D', 'L11-B')
                    # Isolated contract fixtures may omit the Induk proof;
                    # the production registry never permits that omission.
                    or form.get('name') == 'Induk' and 'projection' in form)]
    if not enabled:
        return True
    if not _corporate_projection_containers_valid(decoded):
        return False
    provenance = decoded['provenance']
    if 'projections' not in provenance:
        return False
    from coretax_corporate_projection_l6 import l6_projection_complete
    from coretax_corporate_projection_l10a import l10a_projection_complete
    from coretax_corporate_projection_l3 import l3_projection_complete
    from coretax_corporate_projection_l4 import l4_projection_complete
    from coretax_corporate_projection_l9 import l9_projection_complete
    from coretax_corporate_projection_l11a import l11a_projection_complete
    from coretax_corporate_projection_induk import induk_projection_complete
    from coretax_corporate_projection_l7 import l7_projection_complete
    from coretax_corporate_projection_l8 import l8_projection_complete
    from coretax_corporate_projection_l11c import l11c_projection_complete
    from coretax_corporate_projection_l10c import l10c_projection_complete
    from coretax_corporate_projection_l2 import l2_projection_complete
    from coretax_corporate_projection_l1a import l1a_projection_complete
    from coretax_corporate_projection_l1d import l1d_projection_complete
    from coretax_corporate_projection_l11b import l11b_projection_complete
    for name in set(enabled):
        sections = [section for section in decoded['sections'] if section.get('name') == name]
        reports = [report for report in provenance['projections'] if report.get('form') == name]
        if enabled.count(name) != 1 or len(sections) != 1 or len(reports) != 1:
            return False
        if name == 'L6':
            if not l6_projection_complete(sections[0], reports[0],
                                          primary_sequence=provenance.get('primary_sequence')):
                return False
        else:
            contracts = provenance.get('field_contracts')
            if not isinstance(contracts, dict):
                return False
            binding = next(form for form in forms if isinstance(form, dict)
                           and form.get('name') == name and not form.get('disabled'))
            if name == 'L10-A':
                complete = l10a_projection_complete(sections[0], reports[0], contracts.get(name),
                    decoded.get('coverage'), provenance.get('events'), binding,
                    primary_sequence=provenance.get('primary_sequence'))
            else:
                validator = {'L3': l3_projection_complete, 'L4': l4_projection_complete,
                             'L9': l9_projection_complete, 'L11-A': l11a_projection_complete,
                             'Induk': induk_projection_complete, 'L7': l7_projection_complete,
                             'L8': l8_projection_complete, 'L11-C': l11c_projection_complete,
                             'L10-C': l10c_projection_complete, 'L2': l2_projection_complete,
                             'L1-A': l1a_projection_complete, 'L1-D': l1d_projection_complete, 'L11-B': l11b_projection_complete}[name]
                complete = validator(sections[0], reports[0], contracts.get(name),
                    decoded.get('coverage'), provenance.get('events'), binding,
                    primary_sequence=provenance.get('primary_sequence'))
            if not complete:
                return False
    return True


# Complete display inventory; L10-B and L10-D have separate non-display
# custody contracts. L1-B has only a reviewed disabled/inert profile.
_CORPORATE_REVIEWED_FORMS = frozenset((
    'Induk', 'L1-A', 'L1-D', 'L2', 'L3', 'L4', 'L6', 'L7', 'L8', 'L9',
    'L10-A', 'L10-C', 'L11-A', 'L11-B', 'L11-C'))


def _corporate_registry_complete(*, forms, decoded):
    """Require exact observed inventory before admitting any native record.

    This is a consumer gate over already verified source data. Unknown
    enabled forms, missing projections and surplus DTOs never inherit a
    different form's admission. Disabled bindings were checked for inert
    source roots by the adapter.
    """
    from coretax_corporate import FORMS
    from coretax_corporate_projection_l10b import l10b_nondisplay_covered
    from coretax_corporate_l10d import KIND, FINAL_CUSTODY_BLOCKER

    if (not isinstance(forms, list) or not forms
            or not _corporate_projection_containers_valid(decoded)
            or decoded.get('eligible') is not True
            or not isinstance(decoded.get('coverage'), dict)
            or decoded['coverage'].get('complete') is not True):
        return False
    provenance = decoded['provenance']
    seen, enabled, custody_only = set(), {}, {}
    for binding in forms:
        if not isinstance(binding, dict):
            return False
        name = binding.get('name')
        if not isinstance(name, str) or name not in FORMS or name in seen:
            return False
        seen.add(name)
        if binding.get('paths') != [[FORMS[name][1]]]:
            return False
        if 'disabled' in binding:
            if (binding['disabled'] is not True
                    or any(k in binding for k in ('projection', 'original_custody', 'primary'))
                    or any(binding.get(k) for k in ('grids', 'responses', 'dependencies'))):
                return False
            continue
        if name == 'L10-D':
            proof = binding.get('original_custody')
            if (not isinstance(proof, dict) or proof.get('kind') != KIND
                    or 'projection' in binding):
                return False
            custody_only[name] = proof
            continue
        proof = binding.get('projection')
        if (name not in _CORPORATE_REVIEWED_FORMS | {'L10-B'}
                or not isinstance(proof, dict) or not isinstance(proof.get('kind'), str)):
            return False
        enabled[name] = binding

    if 'Induk' not in enabled:
        return False
    sections = decoded['sections']
    reports = provenance.get('projections')
    contracts = provenance.get('field_contracts')
    if (not isinstance(reports, list) or not isinstance(contracts, dict)
            or len(sections) != len(enabled) or len(reports) != len(enabled)
            or any(not isinstance(item, dict) for item in sections + reports)
            or {item.get('name') for item in sections if isinstance(item.get('name'), str)} != set(enabled)
            or {item.get('form') for item in reports if isinstance(item.get('form'), str)} != set(enabled)
            or set(contracts) != set(enabled) - {'L6', 'L10-B'}):
        return False
    section_by_name = {item['name']: item for item in sections}
    primary_sequence = provenance.get('primary_sequence')
    events = provenance.get('events')
    if (type(primary_sequence) is not int or primary_sequence <= 0
            or not isinstance(events, list)):
        return False
    primary = [event for event in events if isinstance(event, dict)
               and type(event.get('sequence')) is int and event['sequence'] == primary_sequence]
    if len(primary) != 1:
        return False
    for report in reports:
        name, kind = report['form'], report.get('kind')
        offered = enabled[name]['projection']['kind']
        if name == 'L7' and kind == 'corporate-l7-stable-negative-v1':
            negative = enabled[name].get('raw_negative_projection')
            if not isinstance(negative, dict) or negative.get('kind') != kind:
                return False
        elif (name == 'L10-A' and kind == 'corporate-l10a-empty-v1'
              and offered == 'corporate-l10a-populated-v1'):
            if report.get('offered_kind') != offered:
                return False
        elif kind != offered:
            return False
        if name == 'L10-B' and not l10b_nondisplay_covered(section_by_name[name], provenance):
            return False
    originals = provenance.get('non_display_originals', [])
    partials = provenance.get('non_display_partials', [])
    if 'L10-D' in custody_only:
        if (not isinstance(originals, list) or len(originals) != 1
                or not isinstance(originals[0], dict)
                or partials != [{'kind': KIND, 'blocker': FINAL_CUSTODY_BLOCKER}]):
            return False
        candidate = originals[0]
        source = candidate.get('source')
        if (candidate.get('form') != 'L10-D' or candidate.get('kind') != KIND
                or candidate.get('native_admission') is not False
                or candidate.get('blocker') != FINAL_CUSTODY_BLOCKER
                or not isinstance(source, dict)
                or type(source.get('response_sequence')) is not int
                or source['response_sequence'] != primary_sequence
                or source.get('body_sha256') != primary[0].get('sha256')
                or source.get('attempt') != primary[0].get('attempt')
                or source.get('path') != ['L10dFormData']
                or source.get('container') != ['Payload', 'CurrentFormData']):
            return False
    elif originals != [] or partials != []:
        return False
    return True


def _detail_source_reason(*, eligible, corporate, masa, forms, manifest, decoded, projection_complete):
    """Classify why the native JSON source was or was not used.

    Custody/coverage refusal categories stay distinct from the semantic
    projection status: projection_complete is None when the projection was
    never evaluated, so a coverage refusal keeps the coverage_incomplete label.
    """
    return ('native_verified' if eligible else
            'unsupported_tax' if not corporate and not masa else
            'forms_unavailable' if forms is None else
            'capture_incomplete' if not manifest['complete'] else
            'adapter_ineligible' if not decoded['eligible'] else
            'projection_incomplete' if projection_complete is False else 'coverage_incomplete')


@diagnostics.traced('detail')
def _l9_dom_role(structure):
    """Map the reviewed DOM owner and captions to an original request role."""
    from coretax_corporate_projection_l9 import L9_GRIDS, l9_grid_structure
    for index, (name, _) in enumerate(L9_GRIDS):
        expected = l9_grid_structure(index)
        if structure == expected or (index in (4, 11) and structure == {
                **expected, 'groups': [expected['groups'][0], 'LAINNYA']}):
            return name
    return None


def _l9_dom_count_matches(table, total):
    rows, footer = table.get('rows'), table.get('footer', [])
    return (table.get('complete') is True
            and type(table.get('body_row_count')) is int and table['body_row_count'] == total
            and ((type(table.get('source_total')) is int and table['source_total'] == total)
                 or (total == 0 and 'source_total' not in table))
            and isinstance(rows, list) and isinstance(footer, list)
            and len(rows) == total + len(footer) and rows[total:] == footer)


def _track_l9_original_totals(packets, record, scope, detail_url, totals):
    """Pass through originals, retaining only negative completeness evidence.

    The capture/held-file custody checks must run before this iterator.
    Unsupported metadata earns no authority. A contradictory admitted total
    is fatal, not an excuse to replace the original with a DOM count.
    """
    from coretax_corporate_projection_l9 import L9_GRIDS
    from coretax_l9_pagination import valid_query, page_shape
    from coretax_l3b_native import _payload
    from coretax_json import _UnsupportedMetadata
    roles = {(url, name.rsplit('/', 1)[1]): name for name, url in L9_GRIDS}
    for packet in packets:
        ctx = packet['context']
        query = ctx.get('request_json')
        if (isinstance(detail_url, str) and detail_url
                and isinstance(query, dict) and isinstance(query.get('GroupType'), str)
                and ctx.get('method') == 'POST' and ctx.get('status') == 200
                and ctx.get('frame_url') == detail_url and ctx.get('record_id') == record['record_id']
                and ctx.get('scope') == list(scope)):
            role = roles.get((ctx.get('url'), query['GroupType']))
            if role is not None and valid_query(query, record['record_id'], query['GroupType']):
                try:
                    total, _ = page_shape(query, _payload(packet['body']), expected_total=totals.get(role))
                except _UnsupportedMetadata:
                    pass  # An unreviewed response cannot establish a source total.
                else:
                    totals[role] = total
        yield packet


def _reconcile_l9_dom(result, totals):
    """Never certify a DOM fallback that contradicts a verified original total.

    Keep DOM cells and originals separate. Missing/ambiguous owners cannot
    discharge a source count; a footer is not a body record.
    """
    if not totals:
        return
    matches = {name: [] for name in totals}
    for section in result.get('sections', []):
        if section.get('name') != 'L9':
            continue
        for table in section.get('tables', []):
            role = _l9_dom_role(table.get('source_structure'))
            if role in matches:
                matches[role].append(table)
    for role, tables in matches.items():
        total = totals[role]
        if len(tables) == 1 and _l9_dom_count_matches(tables[0], total):
            continue
        result['capture_complete'] = False
        for table in tables:
            table['complete'] = False
            table['warning'] = 'L9 DOM count contradicts verified original response'
        result.setdefault('errors', []).append({'object': role,
            'message': 'L9 DOM count or owner contradicts verified original response; capture incomplete'})
        diagnostics.record('corporate.l9_dom_reconcile', level='WARNING', status='PARTIAL',
                           total=total, count=len(tables))


def _recover_l9_dom_table(page, table, structure, check_cancel):
    """One bounded, owned UI reset. Never enable disabled controls or edit storage.

    A stale empty paginator can disable First/Previous; a genuinely different
    inspected page-size option may trigger a fresh portal read. Refuse if the
    owner or option cannot be established. The subsequent DOM capture must
    still reconcile with the original API total.
    """
    deadline = time.monotonic() + 30
    _require_deadline(deadline, check_cancel)
    if table.evaluate(CORPORATE_STRUCTURE_JS, 'L9') != structure:
        return False
    owner = table.locator('xpath=ancestor::p-table[1]')
    if owner.count() != 1:
        return False
    first = owner.locator('.p-paginator-first:not([disabled]):not(.p-disabled):visible')
    if first.count() == 1 and first.is_enabled():
        _require_deadline(deadline, check_cancel)
        first.click(timeout=min(5000, max(1, int((deadline-time.monotonic())*1000))))
    else:
        label = owner.locator('.p-paginator-rpp-options .p-dropdown-label:visible')
        trigger = owner.locator('.p-paginator-rpp-options .p-dropdown-trigger:visible')
        lists = page.locator('.p-dropdown-items:visible')
        if label.count() != 1 or trigger.count() != 1 or lists.count():
            return False
        current = label.inner_text(timeout=1000).strip()
        if current not in ('10', '50'):
            return False
        _require_deadline(deadline, check_cancel)
        trigger.click(timeout=3000)
        lists.first.wait_for(state='visible', timeout=3000)
        alternative = '10' if current == '50' else '50'
        options = lists.locator('li').filter(has_text=re.compile(r'^\s*'+alternative+r'\s*$'))
        if lists.count() != 1 or options.count() != 1 or not options.is_visible():
            page.keyboard.press('Escape')
            return False
        _require_deadline(deadline, check_cancel)
        options.click(timeout=3000)
    _overlay_wait(page, deadline, check_cancel)
    _require_deadline(deadline, check_cancel)
    return table.evaluate(CORPORATE_STRUCTURE_JS, 'L9') == structure


def _retry_l9_dom_table(page, table, structure, captured, expected, ordinal,
                        max_pages, check_cancel, max_page_size, expected_route=None):
    if _l9_dom_count_matches(captured, expected):
        return captured
    try:
        if _recover_l9_dom_table(page, table, structure, check_cancel):
            retry = capture_table(page, table, ordinal, max_pages, check_cancel=check_cancel,
                                  max_page_size=max_page_size, pin_ownership=True,
                                  expected_route=expected_route)
            if table.evaluate(CORPORATE_STRUCTURE_JS, 'L9') == structure:
                retry['source_structure'] = structure
                if _l9_dom_count_matches(retry, expected):
                    return retry
    except DetailRouteChanged:
        raise
    except (PlaywrightError, _DeadlineExpired):
        # Recovery is best-effort; retain prior evidence but never mask Stop.
        _check_cancel(check_cancel)
    captured['complete'] = False
    captured['warning'] = 'L9 DOM count contradicts verified original response'
    return captured


class DetailRouteChanged(RuntimeError):
    """The detail route left the one verified for this return.

    Carries the held route so the collector can retain it on a PARTIAL record
    instead of storing the live, navigated URL.
    """

    def __init__(self, held_url):
        super().__init__('Detail route changed from the verified return')
        self.held_url = held_url


def capture_detail(page, max_pages=1000, check_cancel=None, *, record=None, folder=None,
                  l9_expected_totals=None, financial_statement=None, on_l3b_dom_progress=None,
                  expected_route=None):
    return _capture_dom_detail(page, max_pages, check_cancel, record=record, folder=folder,
                               l9_expected_totals=l9_expected_totals,
                               financial_statement=financial_statement,
                               on_l3b_dom_progress=on_l3b_dom_progress,
                               expected_route=expected_route)


def _keep_table_on_route_loss(section, captured, name, errors, check_route, sections):
    """Keep a verified table when a route loss follows it.

    Both call sites share one completeness and error policy, so a route loss
    reported after the initial snapshot and one reported after L9 recovery
    produce the same PARTIAL record.
    """
    try:
        check_route()
    except DetailRouteChanged:
        section['tables'].append(captured)
        if not captured['complete']:
            errors.append({'object': name, 'message': captured['warning']})
        sections.append(section)
        raise


def _detail_route_lost_result(expected_route):
    """Settled PARTIAL for a return whose route changed before any extraction.

    No rows are retained, so nothing read from the foreign return can reach
    the workbook, and the held route is kept instead of the navigated one.
    """
    result = {'sections': [], 'capture_complete': False, 'attachments': [],
              'errors': [{'object': 'SPT detail',
                          'message': 'Detail route changed from the verified return'}]}
    if isinstance(expected_route, str):
        result['detail_url'] = expected_route
    return result


def _l9_reviewed_retry(page, table, captured, name, i, financial_required,
                       l9_expected_totals, max_pages, check_cancel, max_page_size,
                       detail_route):
    """Attach reviewed L1 structure and run the bounded L9 count retry."""
    if not (financial_required and name in ('L1-A', 'L1-D', 'L9')):
        return captured
    structure = table.evaluate(CORPORATE_STRUCTURE_JS, name)
    if structure:
        captured['source_structure'] = structure
    if name != 'L9' or not l9_expected_totals:
        return captured
    expected = l9_expected_totals.get(_l9_dom_role(structure))
    if expected is None:
        return captured
    return _retry_l9_dom_table(page, table, structure, captured, expected,
                               i + 1, max_pages, check_cancel, max_page_size,
                               expected_route=detail_route)


def _dom_financial_attachments(page, record, folder, check_cancel, financial_statement, name):
    """Download the Induk financial PDF and classify its incomplete outcomes."""
    from coretax_attachments import download_financial_attachments
    pdf_options = {'financial_statement': financial_statement} if financial_statement is not None else {}
    captured = download_financial_attachments(
        page, record, folder, check_cancel=check_cancel, **pdf_options)
    _check_cancel(check_cancel)
    failures = [{'object': name + '/' + attachment['label'],
                 'message': 'Financial PDF control is unsupported or download incomplete'}
                for attachment in captured if attachment['status'] != 'COMPLETE']
    return captured, failures


def _detail_capture_result(sections, errors, attachments, expected_route):
    meaningful = any(s['fields'] or s['tables'] for s in sections)
    if not meaningful:
        errors.append({'object': 'SPT detail',
                       'message': 'No structured fields or tables captured; unsupported detail layout'})
    result = {'sections': sections, 'capture_complete': meaningful and not errors,
              'errors': errors, 'attachments': attachments}
    if isinstance(expected_route, str):
        result['detail_url'] = expected_route
    return result


def _ppn_catalog_error(page, record, check_cancel):
    """Return the PPN readiness error, or None when the catalog is complete."""
    if record is not None and record['meta'].get('Jenis Pajak') == 'PPN':
        if not _ppn_catalog_ready(page, check_cancel):
            return {'object': 'SPT detail', 'message': 'PPN form catalog is not ready or incomplete'}
    return None


def _detail_route_baseline(page, expected_route):
    """The verified detail route, or the current page route for direct callers.

    Test doubles without a route yield None and keep the previous behavior.
    """
    if isinstance(expected_route, str):
        return expected_route
    current = getattr(page, 'url', None)
    return current if isinstance(current, str) else None


def _require_detail_route(page, expected_route):
    """Refuse traversal when the live route left the verified return."""
    if not isinstance(expected_route, str):
        return
    current = getattr(page, 'url', None)
    if current != expected_route:
        raise DetailRouteChanged(expected_route)


def _dom_table_progress_callback(is_l3b, on_l3b_dom_progress):
    if not (is_l3b and callable(on_l3b_dom_progress)):
        return None

    def table_progress(table_result):
        on_l3b_dom_progress(table_result.get('pages'))
    return table_progress


def _capture_panel_table(page, table, section, name, i, errors, sections, *,
                         financial_required, l9_expected_totals, max_pages, check_cancel,
                         max_page_size, detail_route, on_l3b_dom_progress, check_route):
    """Capture one visible detail table and settle a route loss after it."""
    is_l3b = financial_required and name == 'L3' and table.evaluate(CORPORATE_STRUCTURE_JS, name) == {
        'form': 'L3', 'component': 'rshshr-citr-l3-grid2',
        'groups': ['B. PPh YANG DIPOTONG/DIPUNGUT PIHAK LAIN']}
    table_progress = _dom_table_progress_callback(is_l3b, on_l3b_dom_progress)
    with diagnostics.measure('table', form_ordinal=len(sections) + 1, table_ordinal=i + 1) as timing:
        form_token = _INITIAL_FORM_ORDINAL.set(len(sections) + 1)
        try:
            captured = capture_table(page, table, i + 1, max_pages, check_cancel=check_cancel,
                                     max_page_size=max_page_size,
                                     on_page_progress=table_progress,
                                     pin_ownership=True,
                                     expected_route=detail_route)
        finally:
            _INITIAL_FORM_ORDINAL.reset(form_token)
        timing.update(body_rows=captured.get('body_row_count'), pages=captured.get('pages'),
                      status='COMPLETE' if captured['complete'] else 'PARTIAL')
    # A route loss reported through a snapshot or cursor error is rechecked
    # here, so a PARTIAL result cannot reach L9 recovery or the next tab under
    # a foreign return. Verified rows of the table that just ended stay in the
    # result.
    _keep_table_on_route_loss(section, captured, name, errors, check_route, sections)
    captured = _l9_reviewed_retry(page, table, captured, name, i, financial_required,
                                  l9_expected_totals, max_pages, check_cancel,
                                  max_page_size, detail_route)
    _keep_table_on_route_loss(section, captured, name, errors, check_route, sections)
    section['tables'].append(captured)
    if not captured['complete']:
        errors.append({'object': name, 'message': captured['warning']})


def _detail_route_lost_before_extraction(page, detail_route, check_cancel):
    """Settle a route loss seen before any panel read; True when it ended."""
    try:
        _require_detail_route(page, detail_route)
    except DetailRouteChanged:
        # Stop first, then let a recognized access block outrank plain route
        # loss, so collect_details stops with BLOCKED instead of continuing.
        _check_cancel(check_cancel)
        _refuse_confirmed_portal_block(page, check_cancel, stage='details', point='route_loss')
        return True
    return False


def _capture_dom_detail(page, max_pages, check_cancel, *, record, folder,
                        l9_expected_totals=None, financial_statement=None,
                        on_l3b_dom_progress=None, expected_route=None):
    """Baca panel, field, dan tabel yang didukung; layout tak dikenal tetap parsial."""
    _check_cancel(check_cancel)
    with diagnostics.measure('panel_ready', form_ordinal=1):
        page.locator('.main-content').wait_for(timeout=45000)
        wait_idle(page)
    # The route verified when the return opened is the baseline for the whole
    # detail. Initial readiness, size selection, reset or pagination that
    # switches the route must stop traversal and retain only verified rows
    # under the held route. Test doubles without a route keep the previous
    # behavior.
    detail_route = _detail_route_baseline(page, expected_route)
    if _detail_route_lost_before_extraction(page, detail_route, check_cancel):
        return _detail_route_lost_result(detail_route)
    root = page.locator('.main-content').first
    sections = []
    errors = []
    attachments = []
    financial_required = record is not None and record['meta'].get('Jenis Pajak') == 'PPh Badan'
    financial_attempted = False
    route_lost = False
    ppn_error = _ppn_catalog_error(page, record, check_cancel)
    if ppn_error is not None:
        errors.append(ppn_error)

    def check_route():
        _require_detail_route(page, detail_route)

    def capture_panel(panel, name):
        nonlocal financial_attempted
        # Accordion hanya membuka isi; jangan klik tombol aksi yang belum dikenali.
        with diagnostics.measure('accordion_expand', form_ordinal=len(sections) + 1):
            expanders = panel.locator('.p-accordion-header a[aria-expanded=false]').element_handles()
            try:
                for expander in expanders:
                    _check_cancel(check_cancel)
                    expander.evaluate('(e)=>e.click()')
            finally:
                for expander in expanders:
                    expander.dispose()
            wait_idle(page)
        check_route()
        if panel.locator('.p-accordion-header a[aria-expanded=false]').count():
            errors.append({'object': name, 'message': 'Some accordion sections remain collapsed; their content could not be fully captured'})
        with diagnostics.measure('panel_extract', form_ordinal=len(sections) + 1):
            # Fields, text and route come from one synchronous evaluation, so a
            # return that switches mid-read cannot retain foreign content.
            extracted = panel.evaluate(PANEL_FIELDS_TEXT_JS)
        if isinstance(detail_route, str) and extracted.get('href') != detail_route:
            raise DetailRouteChanged(detail_route)
        section = {'name': name, 'fields': extracted.get('fields'), 'text': extracted.get('text'), 'tables': []}
        tables = panel.locator('table')
        for i in range(tables.count()):
            _check_cancel(check_cancel)
            table = tables.nth(i)
            if not table.is_visible():
                continue
            belongs = table.evaluate('(e)=>e.closest(\".p-tabview-panel\")?.id||\"\"')
            owner = panel.evaluate('(e)=>e.closest(\".p-tabview-panel\")?.id||\"\"')
            if belongs != owner:
                continue
            try:
                _capture_panel_table(page, table, section, name, i, errors, sections,
                                     financial_required=financial_required,
                                     l9_expected_totals=l9_expected_totals,
                                     max_pages=max_pages, check_cancel=check_cancel,
                                     max_page_size=DETAIL_TABLE_PAGE_SIZE,
                                     detail_route=detail_route,
                                     on_l3b_dom_progress=on_l3b_dom_progress,
                                     check_route=check_route)
            except DetailRouteChanged:
                raise
            except Exception as exc:
                check_route()
                _refuse_confirmed_portal_block(page, check_cancel, stage='details', point='table_failure')
                diagnostics.record('capture.partial', level='WARNING', error=exc)
                errors.append({'object': f'{name}/table {i+1}', 'message': _capture_failure_message(exc)})
        sections.append(section)
        # Another form hides Induk; read its inspected href before traversal advances.
        if financial_required and not financial_attempted and name.rsplit(' / ', 1)[-1] == 'Induk':
            check_route()
            financial_attempted = True
            captured, failures = _dom_financial_attachments(
                page, record, folder, check_cancel, financial_statement, name)
            attachments.extend(captured)
            errors.extend(failures)
        nested = panel.locator('.p-tabview')
        if nested.count():
            visit_view(nested.first, name + ' / ')

    def visit_view(view, prefix=''):
        tabs = view.locator(':scope > .p-tabview-nav-container > .p-tabview-nav-content > .p-tabview-nav > li > a[role=tab]')
        if not tabs.count():
            tabs = view.locator(':scope > .p-tabview-nav > li > a[role=tab]')
        # Pembungkus navigasi PrimeNG berbeda; batasi fallback pada view ini.
        if not tabs.count():
            tabs = view.locator('.p-tabview-nav > li > a[role=tab]')
        count = tabs.count()
        if not count:
            raise RuntimeError('No supported tab controls found')
        for i in range(count):
            _check_cancel(check_cancel)
            check_route()
            name = prefix + 'Tab ' + str(i + 1)
            deadline = time.monotonic() + DETAIL_PANEL_TIMEOUT
            failure_stage = 'tab_eligibility'
            try:
                tab = tabs.nth(i)
                if _read_tab_control(
                        lambda timeout: tab.evaluate(
                            '(e)=>e.closest("li").classList.contains("p-disabled")||e.getAttribute("aria-disabled")==="true"',
                            timeout=timeout),
                        check_cancel, deadline):
                    continue
                failure_stage = 'tab_caption'
                caption = _read_tab_control(
                    lambda timeout: tab.inner_text(timeout=timeout),
                    check_cancel, deadline).strip()
                name = prefix + caption
                with diagnostics.measure('panel_ready', form_ordinal=len(sections) + 1):
                    failure_stage = 'tab_click'
                    _click_tab_control(tab, caption, check_cancel, deadline)
                    failure_stage = 'idle_wait'
                    _wait_tab_overlay(page, deadline, check_cancel)
                    failure_stage = 'panel_binding'
                    panel = _wait_tab_panel(view, tab, caption, check_cancel,
                                            deadline=deadline)
                _check_cancel(check_cancel)
                check_route()
                failure_stage = 'panel_capture'
                capture_panel(panel, name)
            except DetailRouteChanged:
                raise
            except Exception as exc:
                _refuse_confirmed_portal_block(page, check_cancel, stage='details', point='panel_failure')
                diagnostics.record('capture.partial', level='WARNING', error=exc,
                                   panel_failure_stage=failure_stage, ordinal=i + 1,
                                   form_ordinal=len(sections) + 1)
                errors.append({'object': name, 'message': _capture_failure_message(exc)})

    view = root.locator('.p-tabview').first
    try:
        if view.count():
            visit_view(view)
        else:
            capture_panel(root, 'Halaman SPT')
    except DetailRouteChanged:
        # The whole traversal stops on confirmed route loss: later tabs, L9
        # recovery and attachment work are abandoned, and only verified A data
        # is returned under A's held route. Stop stays first, and a recognized
        # access block on the foreign page outranks plain route loss.
        _check_cancel(check_cancel)
        _refuse_confirmed_portal_block(page, check_cancel, stage='details', point='route_loss')
        route_lost = True
        errors.append({'object': 'SPT detail', 'message': 'Detail route changed from the verified return'})
    except Exception as exc:
        _refuse_confirmed_portal_block(page, check_cancel, stage='details', point='detail_failure')
        diagnostics.record('capture.partial', level='WARNING', error=exc)
        errors.append({'object': 'SPT detail', 'message': _capture_failure_message(exc)})
    # A confirmed route loss abandons attachment work too; only the settlement
    # and held route remain.
    if financial_required and not financial_attempted:
        attachments.append({'label': 'Laporan Keuangan', 'relative_path': None,
                            'status': 'PARTIAL', 'bytes': 0, 'hash': None})
        if not route_lost:
            errors.append({'object': 'Induk/Laporan Keuangan',
                           'message': 'No inspected corporate Induk found; financial PDF capture unsupported'})
    if record is not None and record['meta'].get('Jenis Pajak') == 'PPN':
        captured_forms = [re.sub(r'[-\s]', '', s['name'].upper()) for s in sections]
        if len(captured_forms) != len(_PPN_FORMS) or set(captured_forms) != _PPN_FORMS:
            errors.append({'object': 'SPT detail', 'message': 'PPN form traversal is incomplete'})
    return _detail_capture_result(sections, errors, attachments, expected_route)


SEARCH_URL = ORIGIN + '/returnsheets/id-ID/taxpayer-search'


def trusted_origin(url):
    """Periksa origin HTTPS lengkap sebelum menerima navigasi atau respons."""
    # Late-bound module ORIGIN: synthetic browser tests patch coretax_browser.ORIGIN.
    # The trust logic itself lives in coretax_portal_request.trusted_origin.
    return _portal_trusted_origin(url, ORIGIN)


class CoretaxLanguageMismatch(RuntimeError):
    """The inspected Indonesian portal contract was not established."""
    public_message = (
        'Coretax UI tidak sedang dalam Bahasa Indonesia. Buka Coretax, ganti setting '
        'Bahasa Indonesia (ID) dengan format angka Indonesia, lalu ulangi sedot.'
    )

    def __init__(self):
        super().__init__(self.public_message)


def require_indonesian_search_route(page):
    """Check the effective route, not just the configured browser locale."""
    if not trusted_origin(page.url):
        raise RuntimeError('Taxpayer search redirected outside the authorized search page; sign in again')
    path = urlparse(page.url).path
    if re.fullmatch(r'/returnsheets/(?!id-ID/)[a-z]{2}(?:-[A-Z]{2})?/taxpayer-search/?', path):
        raise CoretaxLanguageMismatch()
    if path != urlparse(SEARCH_URL).path:
        raise RuntimeError('Taxpayer search redirected outside the authorized search page; sign in again')


def list_taxpayer_id(url):
    if not trusted_origin(url):
        raise RuntimeError('Return list is outside the authorized Coretax HTTPS origin')
    match = re.fullmatch(r'/returnsheets/id-ID/[^/]*returnsheets/([^/]+)/?', urlparse(url).path)
    if not match:
        raise RuntimeError('Unsupported return-list URL; taxpayer provenance cannot be verified')
    return match.group(1)


def verify_detail_url(url, taxpayer_id, record_id=None):
    """Tautkan URL detail dengan wajib pajak dan identitas SPT dari inventaris."""
    if not trusted_origin(url) or not urlparse(url).path.startswith('/returnsheets/'):
        raise RuntimeError('View redirected outside the authorized Coretax return pages; login may have expired')
    segments = urlparse(url).path.split('/')
    if taxpayer_id not in segments:
        raise RuntimeError('Return URL does not identify the selected taxpayer; provenance cannot be verified')
    if record_id is not None and record_id not in segments:
        raise RuntimeError('Return URL does not identify the selected SPT record; provenance cannot be verified')


class ListResponseTimeout(RuntimeError):
    """No fresh, verifiable list response arrived within the existing budget."""


class _ListObserverNavigationMixin:
    """Own one navigation attempt and its committed Document handle."""
    def __init__(self, page, check_cancel=None):
        self.page = page
        self.check_cancel = check_cancel
        self.sequence = 0
        self.latest = None
        self.request_filter = None
        self.direct_pagination_pilot = False
        self._comparing_direct_pages = False
        # One-time self-calibration of the X-DGT-CODE checksum against the
        # portal's own first POST; a mismatch refuses direct mode for the session.
        self.dgt_code_check = 'unobserved'
        self.navigation_source = None
        self.navigation_committed = False
        self.navigation_failed = False
        self.failed = False
        self.pending = {}
        self._document = None
        self._binding_document = False
        self._navigation_attempt = None
        page.on('framenavigated', self.on_navigation)
        page.on('request', self.on_request)
        page.on('requestfailed', self.on_request_failed)
        page.on('response', self.on_response)

    def begin_navigation(self, source_url):
        # A response sequence cannot distinguish an outstanding old request.
        # Admit no requests until this attempt's main document has committed.
        _check_cancel(self.check_cancel)
        self._navigation_attempt = object()
        self._binding_document = False
        self.navigation_source = None
        self.navigation_committed = False
        self.navigation_failed = False
        self.failed = False
        self.pending.clear()
        self.latest = None
        self._release_document()
        _check_cancel(self.check_cancel)
        self.navigation_source = source_url

    def _release_document(self):
        document, self._document = self._document, None
        dispose_owned_document(document)

    def _fail_navigation(self):
        self.navigation_failed = True
        self.pending.clear()
        if not self._binding_document:
            self._release_document()

    def _same_document(self):
        _check_cancel(self.check_cancel)
        document, attempt = self._document, self._navigation_attempt
        try:
            same = document is not None and document.evaluate('(d) => d === document') is True
        except Exception:
            same = False
        _check_cancel(self.check_cancel)
        # The RPC can pump a refusal or a newer attempt after computing True.
        return (same and attempt is not None and attempt is self._navigation_attempt
                and document is self._document and self.navigation_committed
                and not self.navigation_failed and self.navigation_source is not None
                and self._same_navigation(self.page.url))

    def _same_navigation(self, url):
        expected = urlparse(self.navigation_source)
        return (trusted_origin(url)
                and (urlparse(url).path, urlparse(url).query) == (expected.path, expected.query))

    def _handle_committed_navigation(self, attempt):
        # A same-document router notification may be delivered while the
        # initial handle is being acquired. Its identity is checked below
        # before wait/View can succeed; route contradictions latch above.
        if not self._binding_document:
            same = self._same_document()
            if attempt is self._navigation_attempt and not same:
                self._fail_navigation()

    def _bind_navigation_document(self, attempt):
        self.navigation_committed = True
        self._binding_document = True
        document = None
        try:
            _check_cancel(self.check_cancel)
            document = self.page.evaluate_handle('() => document')
            if attempt is not self._navigation_attempt:
                return
            self._document = document
            _check_cancel(self.check_cancel)
            same = not self.navigation_failed and self._same_document()
            if attempt is self._navigation_attempt and not same:
                self._fail_navigation()
        except CaptureCancelled:
            if attempt is self._navigation_attempt:
                self._fail_navigation()
            raise
        except Exception:
            if attempt is self._navigation_attempt:
                self._fail_navigation()
        finally:
            if attempt is self._navigation_attempt:
                self._binding_document = False
                if self.navigation_failed:
                    self._release_document()
            else:
                # A stale callback owns only its own returned handle.
                dispose_owned_document(document)

    def on_navigation(self, frame):
        if self.navigation_source is None or frame != self.page.main_frame:
            return
        if self.navigation_failed:
            return
        if not self._same_navigation(frame.url):
            self._fail_navigation()
            return
        attempt = self._navigation_attempt
        if self.navigation_committed:
            self._handle_committed_navigation(attempt)
            return
        self._bind_navigation_document(attempt)

class _ListObserverResponseMixin:
    """Buffer owned grid responses and verify list ownership."""

    def _grid_request(self, request, url):
        try:
            if (not trusted_origin(url) or not urlparse(url).path.startswith('/returnsheet/api/returnsheets')
                    or request.resource_type not in ('xhr', 'fetch')):
                return
            try:
                frame = getattr(request, 'frame', None)
                main_frame = getattr(self.page, 'main_frame', None)
            except (AttributeError, PlaywrightError):
                return
            if self.navigation_source is not None and (frame is None or main_frame is None):
                return
            if frame is not None and main_frame is not None and frame != main_frame:
                return
            try:
                raw_posted = getattr(request, 'post_data_json', None)
                posted = raw_posted() if callable(raw_posted) else raw_posted
            except PlaywrightError:
                # The real accessor translates malformed/non-JSON bodies to a
                # driver Error; such traffic supplies no original grid proof.
                return
            if request.method != 'POST' or not isinstance(posted, dict):
                return
            taxpayer = posted.get(TAXPAYER_AGGREGATE_FIELD)
            first, size = posted.get('First'), posted.get('Rows')
            # Identity-only auxiliary reads share the list endpoint and envelope,
            # but cannot describe the visible grid or satisfy a fresh-page wait.
            if (not isinstance(taxpayer, str) or not taxpayer
                    or type(first) is not int or first < 0
                    or type(size) is not int or size < 1 or first % size
                    or not isinstance(posted.get('Filters'), list)):
                return
            return posted
        except (ValueError, TypeError, KeyError, AttributeError):
            # Invalid/unreadable request shapes cannot establish grid custody.
            return

    def _calibrate_dgt_code(self, request):
        """Compare our checksum with the portal's own first POST; stop at first mismatch.

        Reads only the nonsecret checksum header by name; the credential-bearing
        header dictionary is never transferred into Python."""
        if self.dgt_code_check != 'unobserved':
            return
        try:
            sent = request.header_value('x-dgt-code')
            body = request.post_data
        except Exception:
            return
        # Only the portal's own POSTs carry the checksum; plain page traffic
        # without the header stays unobserved instead of failing the gate.
        if not isinstance(sent, str) or not isinstance(body, str) or not sent:
            return
        self.dgt_code_check = 'verified' if _dgt_code_matches(sent, body) else 'mismatch'

    def on_request(self, request):
        # Evaluate replacement navigation before grid-admission early returns:
        # acquisition can pump a reload and return its newer Document handle.
        if (self.navigation_source is not None and self.navigation_committed
                and getattr(request, 'resource_type', None) == 'document'
                and getattr(request, 'frame', None) == self.page.main_frame):
            self._fail_navigation()
            return
        if (self._comparing_direct_pages or self.navigation_source is None
                or not self.navigation_committed or self.navigation_failed):
            return
        posted = self._grid_request(request, request.url)
        if posted is None:
            return
        if (not self._same_navigation(self.page.url)
                or posted[TAXPAYER_AGGREGATE_FIELD] != list_taxpayer_id(self.navigation_source)
                or len(self.pending) >= 128):
            self._fail_navigation()
            return
        # Calibration only for an admitted same-navigation, same-taxpayer POST;
        # a foreign or stale request must never set the checksum verdict.
        self._calibrate_dgt_code(request)
        self.pending[id(request)] = request

    def on_request_failed(self, request):
        self.pending.pop(id(request), None)

    def _grid_response_rows(self, response):
        # A known owned failure is terminal even without a JSON rows envelope.
        if not 200 <= response.status < 300:
            self.failed = True
            return None
        if 'json' not in response.headers.get('content-type', '').lower():
            return None
        body_reader = getattr(response, 'body', None)
        body = body_reader() if callable(body_reader) else None
        data = json.loads(body) if isinstance(body, bytes) else response.json()
        if not isinstance(data, dict):
            return None
        if (('IsSuccessful' in data or 'isSuccessful' in data)
                and data.get('IsSuccessful', data.get('isSuccessful')) is not True):
            self.failed = True
            return None
        payload = data.get('Payload', data.get('payload', {}))
        if not isinstance(payload, dict):
            return None
        rows, total = payload.get('Data'), payload.get('TotalRecords')
        if rows is None and type(total) is int and total == 0:
            rows = []
        if not (isinstance(rows, list) and all(isinstance(row, dict) for row in rows)
                and type(total) is int and total >= 0):
            return None
        return body, data, rows, total

    def _store_grid_response(self, response, request, posted, body, data, rows, total):
        binding = None
        if isinstance(body, bytes) and urlparse(response.url).path == SUBMITTED_ENDPOINT:
            rewrite = None
            if self.request_filter is not None:
                posted, rewrite = self.request_filter.effective_binding(request)
            keys = (TAXPAYER_AGGREGATE_FIELD, 'First', 'Rows', 'Filters',
                    'isArchieved', 'LanguageId', 'SortField', 'SortOrder')
            binding = {
                'response_url': response.url, 'method': getattr(request, 'method', None),
                'http_status': response.status, 'frame_url': getattr(getattr(request, 'frame', None), 'url', None),
                'request': {key: posted[key] for key in keys if key in posted} if isinstance(posted, dict) else None,
            }
            if rewrite is not None:
                binding['filter_rewrite'] = rewrite
        self.sequence += 1
        self.latest = {'total': total, 'rows': rows, 'body': body, 'binding': binding,
                       'sequence': self.sequence, 'first': posted['First'], 'page_size': posted['Rows'],
                       'successful': 200 <= response.status < 300
                       and data.get('IsSuccessful', data.get('isSuccessful')) is True}
        if self.direct_pagination_pilot and binding is not None and isinstance(posted, dict):
            # Refuse extra fields rather than silently changing the observed read.
            if set(posted) == set(keys) and response.url == ORIGIN + SUBMITTED_ENDPOINT:
                self.latest['direct_request'] = posted

    def on_response(self, response):
        if self._comparing_direct_pages:
            return
        request = response.request
        if self.navigation_source is not None and self.pending.pop(id(request), None) is not request:
            return
        try:
            posted = self._grid_request(request, response.url)
            if posted is None or self.failed or self.navigation_failed:
                return
            parsed = self._grid_response_rows(response)
            if parsed is None:
                return
            body, data, rows, total = parsed
            self._store_grid_response(response, request, posted, body, data, rows, total)
        except Exception as exc:
            if self.request_filter is not None and isinstance(exc, JsonSafetyError):
                self.request_filter.error = exc
            # An unreadable response cannot replace the last verified event.
            # wait(after) still requires a newer usable event or fails closed.
            pass

class _ListObserverStateMixin:
    """Verify list ownership and wait for a fresh verifiable response."""

    def _refuse_identity(self):
        self._fail_navigation()
        raise RuntimeError('Return-list document or request ownership changed; refusing capture')

    def _finish_identity_wait(self, pending_identity, deadline):
        if pending_identity and not self._binding_document:
            if time.monotonic() >= deadline:
                self._refuse_identity()
            return False
        return pending_identity

    def _check_state(self, *, allow_document_pending=False):
        _check_cancel(self.check_cancel)
        if self.request_filter is not None and self.request_filter.error:
            raise self.request_filter.error
        invalid = self.navigation_source is not None and (
                not self.navigation_committed or self.navigation_failed
                or not self._same_navigation(self.page.url)
                or (not (allow_document_pending and self._binding_document) and not self._same_document()))
        if self.request_filter is not None and self.request_filter.error:
            raise self.request_filter.error
        if invalid:
            self._fail_navigation()
            raise RuntimeError('Return-list document or request ownership changed; refusing capture')
        if self.failed:
            raise RuntimeError('Coretax reported an unsuccessful return-list request')

    def wait(self, after, timeout=45):
        deadline = time.monotonic() + timeout
        pending_identity = False
        while self.sequence <= after or self._binding_document:
            if self._binding_document:
                pending_identity = True
            elif pending_identity:
                pending_identity = self._finish_identity_wait(pending_identity, deadline)
            self._check_state(allow_document_pending=True)
            if time.monotonic() >= deadline:
                if pending_identity:
                    self._refuse_identity()
                raise ListResponseTimeout('No verifiable return-list response. Login expired, access denied, or list API layout changed.')
            self.page.wait_for_timeout(100)
        pending_identity = self._finish_identity_wait(pending_identity, deadline)
        self._check_state()
        wait_idle(self.page)
        self._check_state()
        result = self.latest
        if not result['successful']:
            raise RuntimeError('Coretax reported an unsuccessful return-list request')
        return {**result, 'after_sequence': after}

def _fetch_direct_pages_paced(observer, requests, argument, javascript, document):
    """Dispatch direct-read POSTs one at a time under the read rate limit.

    The in-page batch request normally fans every offset out at once, but the
    shared read ceiling must bound the actual dispatch times: draining count
    tokens up front and then fanning out would send the whole batch
    simultaneously and exceed the configured read rate. This path acquires one
    token and dispatches one in-page request per read.

    A confirmed 401/403 or token/expiry reply stops further dispatch and is
    preserved for the verifier. A later PlaywrightError or malformed/
    ownership-lost result also stops the loop instead of returning None, so an
    already-received terminal refusal is not discarded to [None] * len. Offsets
    that never produced a usable reply are padded with None to align with
    len(requests); the verifier prefers a terminal reason over that padding.
    Pre-dispatch ownership loss or a failed admission wait still returns None.
    """
    replies = []
    for body in requests:
        _check_cancel(observer.check_cancel)
        if not observer._same_document():
            return None
        if not rate_limit_acquire(check_cancel=observer.check_cancel):
            return None
        argument['requests'] = [{'path': SUBMITTED_ENDPOINT,
                                 'method': 'POST', 'body': body}]
        try:
            batch = document.evaluate(javascript, argument)
        except PlaywrightError:
            # Keep the replies already collected; returning None would make the
            # batch wrapper replace the whole list and lose a terminal 401/403.
            break
        _check_cancel(observer.check_cancel)
        if not observer._same_document() or not isinstance(batch, list) or len(batch) != 1:
            # Malformed or ownership-lost result: preserve-and-stop, not discard.
            break
        reply = batch[0]
        replies.append(reply)
        if _direct_failure_reason(reply) in ('authorization_rejected', 'token_expired'):
            # Confirmed access/expiry refusal: never send another read.
            break
    replies.extend([None] * (len(requests) - len(replies)))
    return replies


class ListObserver(_ListObserverNavigationMixin, _ListObserverResponseMixin,
                    _ListObserverStateMixin):
    """Keep one response buffer, freshness marker and bounded document custody."""

    def _fetch_direct_page(self, request, *, retry=False):
        """Read directly from the original submitted document."""
        source = urlparse(self.navigation_source)
        javascript = (
            'async (owned, request) => {'
            ' const current = () => owned === document && location.origin === request.origin'
            ' && location.pathname === request.pathname && location.search === request.search;'
            ' if (!current()) return null;'
            ' const reply = await (' + CORETAX_BROWSER_REQUEST + ')(request);'
            ' return current() ? reply : null;'
            '}'
        )
        payload = {
            'origin': ORIGIN, 'path': SUBMITTED_ENDPOINT, 'method': 'POST',
            'pathname': source.path, 'search': '?' + source.query if source.query else '',
            'tokenPrefix': CORETAX_SESSION_PREFIX, 'body': request, 'rawResponse': True,
            'maxBytes': DEFAULT_TRANSPORT_LIMITS['maxBytes'],
            'headersTimeoutMs': DEFAULT_TRANSPORT_LIMITS['headersTimeoutMs'],
            'idleBodyTimeoutMs': DEFAULT_TRANSPORT_LIMITS['idleBodyTimeoutMs'],
            'totalTimeoutMs': DEFAULT_TRANSPORT_LIMITS['totalTimeoutMs'],
        }
        if retry:
            # Read-only list offsets may repeat a transient failure; the retry
            # budget and backoff live in send_with_retry, never for mutations.
            payload['retry'] = True

        def fetch_once(_request=None):
            _check_cancel(self.check_cancel)
            if not self._same_document():
                return None
            document = self._document
            try:
                reply = document.evaluate(javascript, payload)
            except PlaywrightError:
                # An optional direct request can fail without poisoning the browser path.
                reply = None
            _check_cancel(self.check_cancel)
            return reply if self._same_document() else None

        return send_with_retry(fetch_once, payload, check_cancel=self.check_cancel)

    def _fetch_direct_pages(self, requests):
        """Read several pages concurrently inside the original submitted document."""
        source = urlparse(self.navigation_source)
        javascript = (
            'async (owned, request) => {'
            ' const current = () => owned === document && location.origin === request.origin'
            ' && location.pathname === request.pathname && location.search === request.search;'
            ' if (!current()) return null;'
            ' const replies = await (' + CORETAX_BROWSER_REQUEST_BATCH + ')(request);'
            ' return current() ? replies : null;'
            '}'
        )

        _check_cancel(self.check_cancel)
        if not self._same_document():
            return None
        document = self._document
        argument = {
            'origin': ORIGIN, 'path': SUBMITTED_ENDPOINT, 'method': 'POST',
            'pathname': source.path, 'search': '?' + source.query if source.query else '',
            'tokenPrefix': CORETAX_SESSION_PREFIX, 'rawResponse': True,
            'maxBytes': DEFAULT_TRANSPORT_LIMITS['maxBytes'],
            'headersTimeoutMs': DEFAULT_TRANSPORT_LIMITS['headersTimeoutMs'],
            'idleBodyTimeoutMs': DEFAULT_TRANSPORT_LIMITS['idleBodyTimeoutMs'],
            'totalTimeoutMs': DEFAULT_TRANSPORT_LIMITS['totalTimeoutMs'],
            'requests': [{'path': SUBMITTED_ENDPOINT, 'method': 'POST', 'body': body}
                         for body in requests],
        }
        if rate_limit_enabled():
            # Sequential token-paced dispatch; the helper preserves a terminal
            # 401/403/expiry and pads only undispatched offsets.
            return _fetch_direct_pages_paced(self, requests, argument, javascript, document)
        # The shared read ceiling covers the batch dispatch too: one token per
        # batched read, acquired (in refills, never a deadlock) before the
        # in-page fan-out so the burst cannot bypass the configured pacing.
        if not rate_limit_acquire(count=len(requests), check_cancel=self.check_cancel):
            return None
        try:
            replies = document.evaluate(javascript, argument)
        except PlaywrightError:
            # An optional direct batch can fail without poisoning the browser path.
            replies = None
        _check_cancel(self.check_cancel)
        return replies if self._same_document() else None

    @contextmanager
    def direct_requests(self):
        # Neither the paginator observer nor the filter rewrite owns these POSTs.
        self._comparing_direct_pages = True
        try:
            yield self._fetch_direct_page, self._fetch_direct_pages
        finally:
            self._comparing_direct_pages = False

    def compare_direct_pages(self, pages, taxpayer_id):
        """Replay the exact effective requests after the visible grid is reconciled."""
        with self.direct_requests() as (fetch, _):
            return compare_direct_pagination(pages, taxpayer_id, fetch)


    def close(self):
        self._navigation_attempt = None
        self._binding_document = False
        self.navigation_source = None
        self.navigation_committed = False
        self.page.remove_listener('framenavigated', self.on_navigation)
        self.page.remove_listener('request', self.on_request)
        self.page.remove_listener('requestfailed', self.on_request_failed)
        self.page.remove_listener('response', self.on_response)
        self.latest = None
        self.pending.clear()
        self._release_document()


def _restore_list_response(page, observer, source_url, taxpayer_id, check_cancel=None, *, history=None):
    """Retry one absent response, never a changed owner or another failure."""
    expected = urlparse(source_url)

    def verify_owner():
        current = urlparse(page.url)
        if (list_taxpayer_id(page.url) != taxpayer_id
                or (current.path, current.query) != (expected.path, expected.query)):
            raise RuntimeError('Return-list navigation changed the selected taxpayer or source route; refusing capture')

    # Only the exact predecessor of a successful same-tab View is eligible.
    # The Navigation API is an optimization hint, not record/response custody.
    # A cached page must produce a NEW owned list response or use the ordinary
    # restoration path. Disable history optimization after its first miss.
    if history is not None and history.get('enabled') and history.get('detail_url') == page.url:
        _check_cancel(check_cancel)
        try:
            predecessor = page.evaluate("""expected => {
                const n = window.navigation;
                if (!n || !n.canGoBack || !n.currentEntry) return false;
                const previous = n.entries().find(e => e.index === n.currentEntry.index - 1);
                return !!previous && previous.url === expected;
            }""", source_url)
        except (AttributeError, PlaywrightError):
            predecessor = False
        _check_cancel(check_cancel)
        if predecessor is True:
            observer.begin_navigation(source_url)
            before = observer.sequence
            try:
                with diagnostics.measure('list_restore_history_navigation'):
                    page.go_back(wait_until='domcontentloaded', timeout=3000)
                _check_cancel(check_cancel)
            except PlaywrightError:
                _check_cancel(check_cancel)
                # A failed optional traversal may have left the original
                # detail or reached the exact list. A foreign route is fatal.
                if page.url != history['detail_url']:
                    verify_owner()
                if observer.request_filter is not None and observer.request_filter.error:
                    raise observer.request_filter.error
                if observer.navigation_failed or observer.failed:
                    raise
            else:
                verify_owner()
                try:
                    with diagnostics.measure('list_restore_history_response'):
                        return observer.wait(before, timeout=3)
                except ListResponseTimeout:
                    _check_cancel(check_cancel)
                    verify_owner()
        history['enabled'] = False
    for attempt in range(2):
        _check_cancel(check_cancel)
        if attempt:
            verify_owner()
        observer.begin_navigation(source_url)
        before = observer.sequence
        with diagnostics.measure('list_restore_navigation'):
            page.goto(source_url, wait_until='domcontentloaded', timeout=60000)
            verify_owner()
        try:
            with diagnostics.measure('list_restore_response'):
                return observer.wait(before)
        except ListResponseTimeout:
            _check_cancel(check_cancel)
            verify_owner()
            if attempt:
                raise
    raise ListResponseTimeout('No verifiable return-list response after bounded restoration attempts')


REFERENCE_ROWS_JS = r'''(table) => {
 const value=cell=>{
  const clone=cell.cloneNode(true);
  clone.querySelectorAll('.p-column-title,button,script,style,.p-hidden-accessible,input,textarea,select').forEach(e=>e.remove());
  return (clone.textContent||'').replace(/\s+/g,' ').trim();
 };
 const headerRows=table.tHead ? [...table.tHead.rows].filter(r=>![...r.cells].some(c=>c.querySelector('p-columnfilter,input,select'))) : [];
 if(headerRows.length!==1 || [...headerRows[0].cells].some(c=>c.colSpan!==1||c.rowSpan!==1))return {supported:false};
 const headers=[...headerRows[0].cells].map(value);
 const wanted=['Jenis Pajak','Jenis Surat Pemberitahuan Pajak','Masa Pajak','Status SPT','Kanal','Model SPT'];
 if(wanted.some(h=>headers.filter(v=>v===h).length!==1))return {supported:false};
 const rows=[...table.tBodies].flatMap(b=>[...b.rows]).filter(r=>!r.classList.contains('p-datatable-emptymessage'))
 .filter(r=>!(r.cells.length===1&&r.cells[0].colSpan>1&&/tidak ada data|no records|no data/i.test(r.textContent)));
 if(rows.some(r=>r.cells.length!==headers.length || [...r.cells].some(c=>c.colSpan!==1||c.rowSpan!==1||c.querySelector('table'))))return {supported:false};
 return {supported:true,rows:rows.map(row=>Object.fromEntries(wanted.map(h=>[h,value(row.cells[headers.indexOf(h)])])))};
}'''


_INVENTORY_FAMILIES = {
    'ICT_RCIT': ('ICT_RCITR', 'PPh Badan', 'SPT PPh Badan Rupiah'),
    'VAT_VAT': ('VAT_VATR', 'PPN', 'SPT Masa PPN'),
    'ICT_WIT': ('ICT_WITR', 'PPh Pasal 21/26', 'SPT Masa PPh Pasal 21/26'),
    'ICT_WT': ('ICT_WTR', 'PPh Unifikasi', 'SPT Masa PPh Unifikasi'),
}
_INVENTORY_MONTHS = ('Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni',
                     'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember')
_INVENTORY_PERIOD_CAPTION = re.compile(
    r'(?:' + '|'.join((*_INVENTORY_MONTHS, 'Januari - Desember')) + r') [0-9]{4}')


def _inventory_context(response, source, taxpayer_id, npwp, year, basis, page_number):
    """Bind a response for the same pure safety probe in readiness and capture."""
    if not isinstance(response.get('binding'), dict):
        raise JsonSafetyError('Submitted response lacks verified request/frame/source binding')
    return {
        **response['binding'], 'npwp': npwp, 'year': year, 'year_basis': basis,
        'taxpayer_id': taxpayer_id, 'source_url': source['url'], 'source_status': source['label'],
        'page': page_number, 'sequence': response['sequence'], 'after_sequence': response['after_sequence'],
        'date_format': 'dd-MM-yyyy', 'timezone': None, 'lookup_labels': {},
    }


_INVENTORY_FORM_CODES = frozenset(family[0] for family in _INVENTORY_FAMILIES.values())


def _validate_inventory_families(rows, check_cancel):
    # Source-only contradictions remain fatal even when no DOM layout is usable.
    for api_row in rows:
        _check_cancel(check_cancel)
        tax_code, form_code = api_row.get('TaxTypeCode'), api_row.get('ReturnSheetTypeCode')
        family = _INVENTORY_FAMILIES.get(tax_code) if isinstance(tax_code, str) else None
        if (family and isinstance(form_code, str)
                and form_code in _INVENTORY_FORM_CODES and form_code != family[0]):
            raise JsonSafetyError('Return type contradicts source tax family')


def _inventory_reference_rows(rows, captions_by_row, check_cancel):
    """Apply the exact reviewed source-code and caption contract."""
    verified_labels = {
        'TaxTypeCode': {code: family[1] for code, family in _INVENTORY_FAMILIES.items()},
        'ReturnSheetTypeCode': {family[0]: family[2] for family in _INVENTORY_FAMILIES.values()},
        'ReturnSheetStatusCode': {'SUBMITTED': 'Dilaporkan'},
        'ChannelCode': {'TAXPAYER_PORTAL': 'Portal Wajib Pajak'},
    }
    if len(captions_by_row) != len(rows):
        raise JsonSafetyError('Reference DOM rows contradict source count')
    labels = {field: {} for field in LOOKUP_HEADERS}
    period_aliases, period_labels = {}, {}
    unsupported = None
    for api_row, captions in zip(rows, captions_by_row, strict=True):
        _check_cancel(check_cancel)
        if 'ReturnSheetModel' in api_row and captions['Model SPT'] != api_row['ReturnSheetModel']:
            raise JsonSafetyError('Reference row order/model differs from source identity')
        tax_code = api_row.get('TaxTypeCode')
        family = _INVENTORY_FAMILIES.get(tax_code) if isinstance(tax_code, str) else None
        if family is None:
            unsupported = unsupported or 'unobserved_tax_metadata_schema'
        else:
            form_code = api_row.get('ReturnSheetTypeCode')
            if form_code != family[0]:
                unsupported = unsupported or 'unobserved_tax_metadata_schema'
            period = api_row.get('TaxPeriodCode')
            pattern = (r'0112([0-9]{4})' if tax_code == 'ICT_RCIT'
                       else r'(0[1-9]|1[0-2])\1([0-9]{4})')
            match = re.fullmatch(pattern, period) if isinstance(period, str) else None
            if not match or period[-4:] == '0000':
                unsupported = unsupported or 'unobserved_period_schema'
            else:
                caption = ('Januari - Desember ' if tax_code == 'ICT_RCIT'
                           else _INVENTORY_MONTHS[int(period[:2])-1] + ' ') + period[-4:]
                period_aliases[period] = {period, caption}
                observed = captions['Masa Pajak']
                if observed not in period_aliases[period]:
                    if (re.fullmatch(r'[0-9]{8}', observed)
                            or _INVENTORY_PERIOD_CAPTION.fullmatch(observed)):
                        raise JsonSafetyError('Period reference caption contradicts source code')
                    unsupported = unsupported or 'unsupported_reference_locale'
        for field, header in LOOKUP_HEADERS.items():
            code = api_row.get(field)
            caption = captions[header]
            if not isinstance(code, str) or not caption:
                unsupported = unsupported or 'unsupported_reference_code'
                continue
            known = verified_labels.get(field, {})
            if code in known and caption != known[code]:
                if field in ('TaxTypeCode', 'ReturnSheetTypeCode') and caption in known.values():
                    raise JsonSafetyError('Reference row family differs from source identity')
                unsupported = unsupported or 'unsupported_reference_locale'
            if field == 'TaxPeriodCode':
                period_labels.setdefault(code, set()).add(caption)
            elif code in labels[field] and labels[field][code] != caption:
                raise JsonSafetyError('Conflicting captions for a source reference code')
            labels[field].setdefault(code, caption)
    for code, captions in period_labels.items():
        if len(captions) > 1 and not captions <= period_aliases.get(code, set()):
            raise JsonSafetyError('Conflicting captions for a source reference code')
    # Unsupported rows cannot hide a later known identity/caption contradiction.
    if unsupported:
        return None, unsupported
    return labels, None


def _render_inventory_metadata(body, context, labels, captions, raw_name, reference_source):
    context['lookup_labels'] = labels
    result = adapt_inventory_page(body, context)
    for row, row_captions in zip(result['rows'], captions):
        # One code can have both reviewed renderings on the same page. Keep each
        # bound row's literal display rather than normalizing it to one label.
        row['meta']['Masa Pajak'] = row_captions['Masa Pajak']
        row['source_identity']['body_file'] = 'listing-responses/' + raw_name
        row['source_identity']['rendering'] = {'date_format': context['date_format'], 'timezone': context['timezone'],
                                             'reference_source': reference_source}
    return result


def _inventory_metadata(page, table, response, source, taxpayer_id, npwp, year, basis,
                        page_number, folder, source_number, check_cancel):
    """Adapt a bound submitted page; read only reference captions, not its grid."""
    _check_cancel(check_cancel)
    validate_inventory_rows(response['rows'], taxpayer_id)
    submitted = urlparse(source['url']).path.startswith('/returnsheets/id-ID/submitted-returnsheets/')
    if not submitted:
        return {'eligible': False, 'reason': 'unobserved_status_schema', 'rows': []}
    if not isinstance(response.get('body'), bytes):
        return {'eligible': False, 'reason': 'unavailable_original_response_bytes', 'rows': []}
    context = _inventory_context(response, source, taxpayer_id, npwp, year, basis, page_number)
    # Safety is evaluated before even the narrow reference read or fallback.
    probe = adapt_inventory_page(response['body'], context)
    raw_folder = folder / 'listing-responses'
    raw_folder.mkdir(exist_ok=True)
    raw_name = f'{source_number:04d}-{page_number:04d}-{response["sequence"]:08d}.json'
    with (raw_folder / raw_name).open('xb') as handle:
        handle.write(response['body'])
    _check_cancel(check_cancel)
    if not response['rows']:
        return probe
    _validate_inventory_families(response['rows'], check_cancel)
    references = table.evaluate(REFERENCE_ROWS_JS)
    if not references.get('supported'):
        return {'eligible': False, 'reason': 'unsupported_reference_layout', 'rows': []}
    captions = references['rows']
    labels, unsupported = _inventory_reference_rows(response['rows'], captions, check_cancel)
    if unsupported:
        return {'eligible': False, 'reason': unsupported, 'rows': []}
    context['timezone'] = page.evaluate('() => Intl.DateTimeFormat().resolvedOptions().timeZone')
    _check_cancel(check_cancel)
    return _render_inventory_metadata(response['body'], context, labels, captions, raw_name,
                                      'bound-current-grid-reference-cells')


def _direct_baseline(value, npwp, year, basis):
    if isinstance(value, dict):
        return matched_inventory_baseline(value, npwp, year, basis)
    if value is not None:
        try:
            with Path(value).open('rb') as handle:
                return read_direct_baseline(handle, npwp, year, basis)
        except (OSError, TypeError, ValueError):
            return None  # Invalid or unavailable optional evidence leaves browser capture in charge.
    return None


def _saved_direct_partition(baseline, source, index):
    if baseline is None or index >= len(baseline['audit']):
        return None
    audit = baseline['audit'][index]
    if not isinstance(audit, dict):
        return None
    # Admission needs a reconciled json partition whose rows carry the
    # body digests the live tail verifier re-checks page by page. A
    # matched direct pilot is sufficient but no longer necessary: the
    # verifier's page-one and per-page digest gates are the live proof,
    # and any mismatch discards the whole tail back to browser paging.
    partition_keys = ('list_filter', 'list_catalog_sha256', 'list_catalog_binding_sha256')
    records = [row for row in baseline['records'] if isinstance(row, dict)
               and row.get('list_url') == source['url']
               and all(row.get(key) == source.get(key) for key in partition_keys)]
    total = audit.get('total')
    if (audit.get('status') != source['label'] or audit.get('result') != 'RECONCILED'
            or audit.get('used_source') != 'json' or type(total) is not int
            or total != len(records) or not records
            or any(audit.get(key) != source.get(key) for key in partition_keys)
            or not all(isinstance(row.get('source_identity'), dict)
                       and isinstance(row['source_identity'].get('body_sha256'), str)
                       for row in records)):
        return None
    size = records[0].get('list_page_size')
    if type(size) is not int or not 0 < size <= 100:
        return None
    for offset, row in enumerate(records):
        if (row.get('list_page_size') != size or row.get('list_page') != offset // size + 1
                or row.get('row_position') != offset % size
                or not isinstance(row.get('meta'), dict) or not isinstance(row.get('source_identity'), dict)):
            return None
    return size, records


def _verified_head_matches(head, records, size):
    """Page-one rows must equal the baseline head exactly, evidence included."""
    return any(
        row['record_id'] != baseline.get('record_id') or row['meta'] != baseline['meta']
        or row['source_fields'] != baseline.get('source_fields')
        or row['source_identity']['body_sha256'] != baseline['source_identity'].get('body_sha256')
        for row, baseline in zip(head, records[:size], strict=True))


def _direct_tail_replies(firsts, query_of, fetch, fetch_many, concurrency, check_cancel):
    """Yield per-batch lists of (first, reply) pairs in `firsts` order.

    A malformed batch reply list degrades to per-item failures so the caller's
    validation reports the same fixed reason the sequential path would. The
    batch grouping lets the stager scan every already-dispatched outcome for a
    terminal auth/expiry failure before degrading on an ordinary defect."""
    if concurrency > 1 and fetch_many is not None:
        for index in range(0, len(firsts), concurrency):
            _check_cancel(check_cancel)
            batch = firsts[index:index + concurrency]
            replies = fetch_many([query_of(first) for first in batch])
            if not isinstance(replies, list) or len(replies) != len(batch):
                replies = [None] * len(batch)
            yield list(zip(batch, replies))
    else:
        for index, first in enumerate(firsts):
            _check_cancel(check_cancel)
            if index and _DIRECT_PAGE_JITTER_MS[1] > 0:
                # Pacing between direct reads mirrors the DOM path (API-5).
                time.sleep(random.uniform(*_DIRECT_PAGE_JITTER_MS) / 1000)  # nosec B311
            yield [(first, fetch(query_of(first)))]


def _stage_verified_direct_page(check_cancel, sequence_base, expected, first, reply, *,
                                size, total, taxpayer_id,
                                first_context, timezone, binding, query, staged, staged_bytes):
    """Validate one fetched tail page exactly as the sequential loop did.

    Returns (added_bytes, reason); a None reason means the page is staged."""
    if (not isinstance(reply, dict) or type(reply.get('status')) is not int
            or not 200 <= reply['status'] < 300 or not isinstance(reply.get('raw'), str)):
        return 0, _direct_failure_reason(reply)
    body = reply['raw'].encode('utf-8')
    staged_bytes += len(body)
    if staged_bytes > DIRECT_BASELINE_MAX_BYTES:
        return 0, 'byte_budget'
    digest = sha256(body).hexdigest()
    if any(row['source_identity'].get('body_sha256') != digest for row in expected):
        return 0, 'body_digest_mismatch'
    actual, rows, identifiers, unsupported = read_inventory_page(body, query, taxpayer_id)
    if unsupported or actual != total or identifiers != [row.get('record_id') for row in expected]:
        return 0, 'page_identity_mismatch'
    _validate_inventory_families(rows, check_cancel)
    page_number = first // size + 1
    sequence = sequence_base + len(staged) + 1
    context = {**first_context, 'request': query, 'http_status': reply['status'],
               'sequence': sequence, 'after_sequence': sequence - 1,
               'page': page_number, 'timezone': timezone}
    captions = [row['meta'] for row in expected]
    if any(not all(isinstance(caption.get(key), str)
                   for key in (*LOOKUP_HEADERS.values(), 'Model SPT')) for caption in captions):
        return 0, 'caption_unverified'
    labels, unsupported = _inventory_reference_rows(rows, captions, check_cancel)
    if unsupported:
        return 0, 'reference_unverified'
    projected = _render_inventory_metadata(body, context, labels, captions, '',
                                           'bound-verified-browser-snapshot')
    if (not projected['eligible'] or any(
            current['source_fields'] != earlier.get('source_fields') or current['meta'] != earlier['meta']
            for current, earlier in zip(projected['rows'], expected, strict=True))):
        return 0, 'projection_mismatch'
    staged.append(({'body': body, 'total': total, 'first': first, 'page_size': size,
                    'sequence': sequence, 'binding': {**binding, 'request': query}}, projected))
    return len(body), None


class _ObserverReplyTransport:
    """Portal adapter: fetch direct replies through the owned document observer."""

    def __init__(self, observer):
        self._observer = observer

    def fetch_one(self, query):
        # Read-only list offsets may repeat a transient failure; the retry
        # budget and backoff live in send_with_retry, never for mutations.
        return self._observer._fetch_direct_page(query, retry=True)

    def fetch_many(self, queries):
        return self._observer._fetch_direct_pages(queries)


class DirectTailVerification:
    """Verify one direct tail behind the reply-transport seam.

    Callers supply scope, a concurrency bound and the Stop callback; the
    transport varies only in how replies are fetched. Gate order, batching,
    Stop placement, malformed degradation and staged-byte accounting are
    owned here, so every adapter shares one verification policy. A
    synthetic transport in tests serves canned replies through the same
    seam instead of a browser page.
    """

    def __init__(self, transport, *, scope, concurrency_bound, check_cancel):
        self._transport = transport
        self._scope = scope
        self._concurrency = max(1, min(4, int(concurrency_bound)))
        self._check_cancel = check_cancel

    def verify(self, response, adapted, saved, source, max_pages, sequence_base):
        """Return staged pages and a fixed, non-sensitive decision reason."""
        observer = getattr(self._transport, '_observer', None)
        if getattr(observer, 'dgt_code_check', None) == 'mismatch':
            # The portal checksum cannot be reproduced; refuse direct mode
            # before any direct read is issued (API-4).
            return None, 'dgt_code_mismatch'
        request = response.get('direct_request')
        if not saved:
            return None, 'baseline_unavailable'
        if not request or response['first'] != 0:
            return None, 'unsupported_request'
        if not adapted['eligible']:
            return None, ('unsupported_date_rendering' if adapted.get('reason') == 'unsupported_date_rendering'
                          else 'page_one_ineligible')
        size, records = saved
        total = response['total']
        if total != len(records) or request['Rows'] != size or total <= size or total > max_pages * size:
            return None, 'page_shape_mismatch'
        head = adapted['rows']
        if len(head) != size or _verified_head_matches(head, records, size):
            return None, 'page_one_mismatch'
        npwp, year, basis, taxpayer_id = self._scope
        first_context = _inventory_context(response, source, taxpayer_id, npwp, year, basis, 1)
        timezone = head[0]['source_identity']['rendering']['timezone']
        if timezone != 'Asia/Jakarta':
            return None, 'unsupported_date_rendering'

        binding = response['binding']

        def query_of(first):
            return {**request, 'First': first}

        firsts = list(range(size, total, size))
        replies = _direct_tail_replies(firsts, query_of, self._transport.fetch_one,
                                       self._transport.fetch_many, self._concurrency,
                                       self._check_cancel)
        return self._stage_pages(
            replies, records=records, size=size, total=total, taxpayer_id=taxpayer_id,
            first_context=first_context, timezone=timezone, binding=binding,
            query_of=query_of, sequence_base=sequence_base)

    def _stage_pages(self, replies, *, records, size, total, taxpayer_id, first_context,
                     timezone, binding, query_of, sequence_base):
        """Stage verified tail pages; any defect discards the whole tail.

        Every reply in an already-dispatched batch is scanned before
        degrading: a terminal auth/expiry outcome must surface even when an
        earlier page in the same batch failed for an ordinary reason."""
        staged = []
        staged_bytes = 0
        for batch in replies:
            defect = None
            for first, reply in batch:
                try:
                    added, reason = _stage_verified_direct_page(
                        self._check_cancel, sequence_base, records[first:first + size], first, reply,
                        size=size, total=total, taxpayer_id=taxpayer_id,
                        first_context=first_context, timezone=timezone, binding=binding,
                        query=query_of(first), staged=staged, staged_bytes=staged_bytes)
                except (JsonSafetyError, UnicodeError):
                    # A malformed reply is a fixed degradation for every adapter.
                    # Cancellation and ownership failures are not malformed replies.
                    defect = defect or 'invalid_response'
                    continue
                if reason is None:
                    staged_bytes += added
                else:
                    defect = defect or reason
            if defect is None:
                continue
            terminal = next((reason for reason in map(_direct_failure_reason,
                                 (reply for _, reply in batch))
                             if reason in ('authorization_rejected', 'token_expired')), None)
            reason = terminal or defect
            if reason == 'token_expired':
                # The session ends mid-tail: stop the whole capture, not
                # just this partition.
                observer = getattr(self._transport, '_observer', None)
                if observer is not None:
                    observer.expiring = True
            return None, reason
        return staged, 'exact_match'


def _direct_failure_reason(reply):
    """Classify one failed direct reply without exposing raw driver text."""
    if not isinstance(reply, dict):
        return 'request_failed'
    error = reply.get('error')
    if error in ('token', 'token_expired'):
        return 'token_expired'
    if error == 'timeout':
        return 'request_timeout'
    if error == 'transport':
        return 'request_failed'
    if error == 'too_large':
        return 'byte_budget'
    if type(reply.get('status')) is int:
        status = reply['status']
        if status in (401, 403):
            return 'authorization_rejected'
        if status == 429 or 500 <= status <= 599:
            return 'request_failed'
    return 'request_failed'


def _verified_direct_tail(observer, response, adapted, scope, source, saved, max_pages, fetch):
    """Sequential-adapter entry: dgt gate first, then the shared verification seam."""
    if getattr(observer, 'dgt_code_check', None) == 'mismatch':
        return None, 'dgt_code_mismatch'
    verifier = DirectTailVerification(
        _ObserverReplyTransport(observer), scope=scope,
        concurrency_bound=getattr(observer, 'direct_concurrency', 1),
        check_cancel=observer.check_cancel)
    return verifier.verify(response, adapted, saved, source, max_pages, observer.sequence)


SEARCH_RESULT_TIMEOUT_MS = 45000

# Jitter between consecutive direct page reads (API-5); the DOM path paces the
# same way because the WAF reacted to request bursts.
_DIRECT_PAGE_JITTER_MS = (50, 250)


class TaxpayerSearchTimeout(PlaywrightTimeoutError):
    """Owned desktop hint built only from fixed reasons, never exception text."""
    _HINTS = {
        'unavailable': 'Pengamatan jaringan tidak tersedia.',
        'http_401': 'Teramati HTTP 401 pada aktivitas browser selama pencarian.',
        'http_403': 'Teramati HTTP 403 pada aktivitas browser selama pencarian.',
        'http_429': 'Teramati HTTP 429 pada aktivitas browser selama pencarian.',
        'http_5xx': 'Teramati respons HTTP 5xx pada aktivitas browser selama pencarian.',
        'transport': 'Teramati kegagalan transport jaringan selama pencarian.',
        'no_traffic': 'Tidak ada XHR/fetch baru dalam scope pengamatan yang teramati.',
        'unverified': 'Aktivitas browser teramati, tetapi hasil belum terverifikasi.',
    }

    def __init__(self, reason='unverified', *, limited=False):
        self._reason = reason if type(reason) is str and reason in self._HINTS else 'unverified'
        self._limited = limited if type(limited) is bool else False
        super().__init__(self.public_message)

    @property
    def public_message(self):
        hint = self._HINTS[self._reason]
        if self._limited:
            hint += ' Pengamatan terbatas.'
        return ('Pencarian NPWP belum menghasilkan satu baris yang terverifikasi. ' + hint +
                ' Periksa pesan portal; pengamatan ini belum menentukan penyebab kegagalan.')


class _SearchDiagnostics:
    """Bounded passive metadata; never read request headers/body or response text."""
    def __init__(self, page):
        self.page = page
        self.started = time.monotonic()
        self.observation = 'complete'
        self.active = True
        self.tracked = {}
        self.listeners = []
        self.counts = dict.fromkeys(('search_requests', 'search_responses', 'search_failed',
            'search_http_1xx', 'search_http_2xx', 'search_http_3xx', 'search_http_4xx',
            'search_http_5xx', 'search_http_401', 'search_http_403', 'search_http_429'), 0)

    def __enter__(self):
        for event, handler in (('request', self._request), ('response', self._response),
                               ('requestfailed', self._failed)):
            try:
                self.page.on(event, handler)
                self.listeners.append((event, handler))
            except Exception:
                self.observation = 'unavailable'
        return self

    def _request(self, request):
        if not self.active:
            return
        try:
            if (request.resource_type not in ('xhr', 'fetch')
                    or request.frame != self.page.main_frame
                    or not trusted_origin(request.url)
                    or not trusted_origin(self.page.url)
                    or urlparse(self.page.url).path != urlparse(SEARCH_URL).path):
                return
            key = id(request)
            if key in self.tracked:
                return
            if len(self.tracked) >= 128:
                if self.observation != 'unavailable':
                    self.observation = 'limited'
                return
            # Retain only bounded handles/flags for event identity, never copies
            # of their private request material. Clear them on every exit.
            self.tracked[key] = [request, 0]
            self.counts['search_requests'] += 1
        except (KeyError, TypeError, AttributeError):
            self.observation = 'unavailable'

    def _response(self, response):
        if not self.active:
            return
        try:
            request = response.request
            entry = self.tracked.get(id(request))
            if entry is None or entry[0] is not request or entry[1] & 1:
                return
            status = response.status
            if type(status) is not int or not 100 <= status <= 599:
                self.observation = 'unavailable'
                return
            entry[1] |= 1
            self.counts['search_responses'] += 1
            self.counts[f'search_http_{status // 100}xx'] += 1
            if status in (401, 403, 429):
                self.counts[f'search_http_{status}'] += 1
        except (KeyError, TypeError, AttributeError):
            self.observation = 'unavailable'

    def _failed(self, request):
        if not self.active:
            return
        try:
            entry = self.tracked.get(id(request))
            if entry is not None and entry[0] is request and not entry[1] & 2:
                entry[1] |= 2
                self.counts['search_failed'] += 1
        except (KeyError, TypeError, AttributeError):
            self.observation = 'unavailable'

    def timeout_error(self):
        if self.observation == 'unavailable':
            reason = 'unavailable'
        else:
            # Prefer the most actionable hint; the event retains every count.
            code = next((code for code in (429, 403, 401) if self.counts[f'search_http_{code}']), None)
            if code is not None:
                reason = f'http_{code}'
            elif self.counts['search_http_5xx']:
                reason = 'http_5xx'
            elif self.counts['search_failed']:
                reason = 'transport'
            elif not self.counts['search_requests']:
                reason = 'no_traffic'
            else:
                reason = 'unverified'
        return TaxpayerSearchTimeout(reason, limited=self.observation == 'limited')

    def __exit__(self, exc_type, exc, traceback):
        self.active = False
        duration = (time.monotonic() - self.started) * 1000
        for event, handler in self.listeners:
            try:
                self.page.remove_listener(event, handler)
            except Exception:
                self.observation = 'unavailable'
        cancelled = exc_type is not None and not issubclass(exc_type, Exception)
        result = ('cancelled' if cancelled else 'matched' if exc_type is None else
                  'timeout' if isinstance(exc, PlaywrightTimeoutError) else 'error')
        table = 'unavailable'
        try:
            if not cancelled:
                try:
                    observed_table = self.page.locator('.main-content').first.evaluate('''root => {
                        const tables = root.getElementsByTagName('table');
                        if (!tables.length) return 'missing';
                        if (tables.length > 32) return 'unavailable';
                        let visible = false;
                        for (const t of tables) {
                            const style = getComputedStyle(t);
                            if (!t.getClientRects().length || style.visibility === 'hidden' || style.visibility === 'collapse') continue;
                            visible = true;
                            if (t.querySelector('tbody tr')) return 'rows_present';
                        }
                        return visible ? 'empty' : 'hidden';
                    }''', timeout=100)
                    if type(observed_table) is str and observed_table in {'missing', 'hidden', 'empty', 'rows_present', 'unavailable'}:
                        table = observed_table
                except Exception:  # nosec B110 - Owned cleanup is best effort; preserve the original outcome.
                    pass
            fields = self.counts if self.observation != 'unavailable' else {}
            diagnostics.record('search.result', level='INFO' if result == 'matched' else 'WARNING',
                               search_result=result, search_observation=self.observation,
                               search_table=table, duration_ms=duration, **fields)
        finally:
            self.tracked.clear()
        return False


def _find_taxpayer_row(page, npwp, check_cancel):
    page.locator('#ObjectPermitNumber').wait_for(state='visible', timeout=45000)
    page.locator('#ObjectPermitNumber').fill(npwp)
    with _SearchDiagnostics(page) as probe:
        _check_cancel(check_cancel)
        page.locator('#ObjectPermitNumber').press('Enter')
        deadline = time.monotonic() + SEARCH_RESULT_TIMEOUT_MS / 1000
        row = page.locator('table tbody tr').filter(has_text=npwp)
        while True:
            _check_cancel(check_cancel)
            remaining = (deadline - time.monotonic()) * 1000
            if remaining <= 0:
                raise probe.timeout_error() from None
            try:
                row.first.wait_for(state='visible', timeout=min(100, remaining))
                break
            except PlaywrightTimeoutError:
                continue
        _check_cancel(check_cancel)
        wait_idle(page)
        _check_cancel(check_cancel)
        if row.count() != 1:
            raise RuntimeError('NPWP search was ambiguous; refusing to select a different taxpayer')
        cells = [s.strip() for s in row.locator('td').all_inner_texts()]
        exact = next((i for i, s in enumerate(cells) if s == npwp), None)
        if exact is None:
            raise RuntimeError('NPWP search returned no exact NPWP match; input is not normalized')
        taxpayer_name = cells[exact + 1] if exact + 1 < len(cells) else ''
        return row, taxpayer_name


def _verify_inventory_source(page, source, taxpayer_id):
    if (list_taxpayer_id(page.url) != taxpayer_id
            or urlparse(page.url).path != urlparse(source['url']).path
            or urlparse(page.url).query != urlparse(source['url']).query):
        raise RuntimeError('Submitted navigation changed the selected list or taxpayer; refusing capture')


def _open_inventory_source(page, source, taxpayer_id, observer):
    before = observer.sequence
    if observer.direct_pagination_pilot:
        # Only the pilot needs a document handle for its later in-page reads.
        # Bind it during the normal navigation, before any grid request.
        observer.begin_navigation(source['url'])
    try:
        page.goto(source['url'], wait_until='domcontentloaded', timeout=60000)
    except PlaywrightError as exc:
        _check_cancel(observer.check_cancel)
        raise RuntimeError('Submitted navigation failed; refusing inventory capture') from exc
    _verify_inventory_source(page, source, taxpayer_id)
    response = observer.wait(before)
    _verify_inventory_source(page, source, taxpayer_id)
    return response


def _open_taxpayer_search(page, npwp, check_cancel):
    _check_cancel(check_cancel)
    # Request the existing inspected Indonesian route, not an account-setting
    # change. The portal may still redirect or render a different language.
    page.goto(SEARCH_URL, wait_until='domcontentloaded', timeout=60000)
    _check_cancel(check_cancel)
    require_indonesian_search_route(page)
    row, taxpayer_name = _find_taxpayer_row(page, npwp, check_cancel)
    _check_cancel(check_cancel)
    require_indonesian_search_route(page)
    return row, taxpayer_name


def _bind_submitted_taxpayer(page, row, observer, check_cancel):
    before = observer.sequence
    _check_cancel(check_cancel)
    select = row.get_by_role('button', name='Pilih', exact=True)
    if select.count() == 0:
        # Missing controls alone do not establish a language mismatch.
        # Preserve the bounded locator wait for delayed or absent controls.
        english = row.get_by_role('button', name='Select', exact=True)
        select.or_(english).first.wait_for(state='visible')
        _check_cancel(check_cancel)
        require_indonesian_search_route(page)
        if select.count() == 0 and english.count() == 1 and english.is_visible():
            raise CoretaxLanguageMismatch()
    if select.count() != 1 or not select.is_visible() or not select.is_enabled():
        raise RuntimeError('No unique visible taxpayer selection control; refusing capture')
    _check_cancel(check_cancel)
    select.evaluate('(e)=>e.click()')
    observer.wait(before)
    _check_cancel(check_cancel)
    if (trusted_origin(page.url) and re.fullmatch(
            r'/returnsheets/(?!id-ID/)[a-z]{2}(?:-[A-Z]{2})?/[^/]*returnsheets/[^/]+/?',
            urlparse(page.url).path)):
        raise CoretaxLanguageMismatch()
    taxpayer_id = list_taxpayer_id(page.url)
    links = page.locator('a[href]').evaluate_all('(els)=>els.map(e=>({href:e.getAttribute(\"href\"),label:e.innerText.trim()}))')
    sources = []
    localized_link_mismatch = False
    for link in links:
        _check_cancel(check_cancel)
        # Fragment variants are one document, not independent status grids.
        url = urldefrag(urljoin(page.url, link['href'])).url
        try:
            linked_taxpayer = list_taxpayer_id(url)
        except RuntimeError:
            continue
        if (linked_taxpayer == taxpayer_id
                and urlparse(url).path.rstrip('/') == '/returnsheets/id-ID/submitted-returnsheets/' + taxpayer_id):
            if link['label'] != 'SPT Dilaporkan':
                localized_link_mismatch = True
                continue
            if url not in [s['url'] for s in sources]:
                sources.append({'url': url, 'label': link['label']})
    if not sources and localized_link_mismatch:
        raise CoretaxLanguageMismatch()
    if len(sources) != 1:
        raise RuntimeError('No unique inspected submitted SPT list; refusing inventory capture')
    return taxpayer_id, sources


def bind_mpn_taxpayer(page, npwp, year, check_cancel=None):
    """Bind MPN to Coretax's inspected taxpayer selection before reading Accounting."""
    _check_cancel(check_cancel)
    npwp, year = validate_scope(npwp, year)
    row, taxpayer_name = _open_taxpayer_search(page, npwp, check_cancel)
    observer = ListObserver(page, check_cancel=check_cancel)
    try:
        _, sources = _bind_submitted_taxpayer(page, row, observer, check_cancel)
    finally:
        observer.close()
    return {'npwp': npwp, 'year': year, 'year_basis': 'period',
            'taxpayer_name': taxpayer_name, 'sources': sources}


@diagnostics.traced('inventory')
def collect_inventory(page, npwp, year, basis, folder, max_pages=1000, on_progress=None, check_cancel=None,
                      *, direct_pagination_pilot=False, direct_pagination_baseline=None,
                      direct_pagination_auto=False, direct_concurrency=1, cached_catalog_facts=None):
    """Collect inventory; classify explicit portal warnings before recovery."""
    try:
        return _collect_inventory(page, npwp, year, basis, folder, max_pages, on_progress, check_cancel,
                                  direct_pagination_pilot=direct_pagination_pilot,
                                  direct_pagination_baseline=direct_pagination_baseline,
                                  direct_pagination_auto=direct_pagination_auto,
                                  direct_concurrency=direct_concurrency,
                                  cached_catalog_facts=cached_catalog_facts)
    except (PlaywrightError, RuntimeError) as exc:
        # Invalid input and source-safety refusals are not a reason to query
        # the page or relabel the original outcome.
        if not isinstance(exc, JsonSafetyError):
            _refuse_confirmed_portal_block(page, check_cancel, stage='inventory', point='inventory_failure')
        raise


def _initial_inventory_filter_plan(page, year, basis, check_cancel, cached_facts=None):
    retry_missing_catalog = False
    try:
        diagnostics.record('catalog.checkpoint', catalog_stage='planning')
        catalog = read_period_catalog(page) if basis == 'period' else None
        _check_cancel(check_cancel)
        filter_plan = plan_year_filters(catalog, year, basis)
        if not filter_plan['eligible'] and basis == 'period':
            cached_plan = plan_year_filters_cached(cached_facts, year)
            if cached_plan['eligible']:
                filter_plan = cached_plan
        # A cached plan already filters; readiness recovery would only
        # re-open the same source page to chase a catalog it cannot use.
        retry_missing_catalog = (basis == 'period' and catalog is None
                                 and filter_plan.get('catalog_source') != 'cached_facts')
    except Exception:
        _check_cancel(check_cancel)
        filter_plan = {'eligible': False, 'filters': [], 'reason': 'period_catalog_unavailable'}
    return filter_plan, retry_missing_catalog


def _plan_inventory_sources(sources, filter_plan):
    planned_sources = []
    for source in sources:
        submitted = (urlparse(source['url']).path.startswith('/returnsheets/id-ID/submitted-returnsheets/')
                     and source['label'] == 'SPT Dilaporkan')
        if submitted and filter_plan['eligible']:
            for condition in filter_plan['filters']:
                planned = {**source, 'list_filter': condition,
                           'list_catalog_sha256': filter_plan['catalog_sha256'],
                           'list_catalog_binding_sha256': filter_plan['catalog_binding_sha256'],
                           'filter_mode': 'period-year-candidates'}
                if filter_plan.get('catalog_source') == 'cached_facts':
                    planned['filter_catalog_source'] = 'cached_facts'
                planned_sources.append(planned)
        else:
            planned_sources.append({**source, 'filter_mode': 'unfiltered',
                                    'filter_reason': filter_plan.get('reason', 'unobserved_status_filter')
                                    if submitted else 'unobserved_status_filter'})
    return planned_sources


def _recover_inventory_catalog(page, source, taxpayer_id, observer, npwp, year, basis,
                               filter_plan, check_cancel, cached_facts=None):
    # The submitted page can populate a cache absent on landing.
    # Observe it before saving rows; reuse this page on fallback.
    ready_response = _open_inventory_source(page, source, taxpayer_id, observer)
    _check_cancel(check_cancel)
    # Even a page discarded for a recovered filter must prove its
    # original request/row ownership before any further navigation.
    ready_page = ready_response['first'] // ready_response['page_size'] + 1
    adapt_inventory_page(ready_response['body'], _inventory_context(
        ready_response, source, taxpayer_id, npwp, year, basis, ready_page))
    diagnostics.record('catalog.checkpoint', catalog_stage='readiness')
    try:
        catalog = read_period_catalog(page)
        _check_cancel(check_cancel)
        if catalog is None:
            # One bounded grace period, with Stop checks between
            # short waits. Never refresh cache or request metadata.
            for _ in range(5):
                _check_cancel(check_cancel)
                page.wait_for_timeout(100)
            _check_cancel(check_cancel)
            catalog = read_period_catalog(page)
            _check_cancel(check_cancel)
        filter_plan = plan_year_filters(catalog, year, basis)
        if not filter_plan['eligible']:
            cached_plan = plan_year_filters_cached(cached_facts, year)
            if cached_plan['eligible']:
                filter_plan = cached_plan
    except Exception:
        _check_cancel(check_cancel)
        diagnostics.record('catalog.validation', catalog_reason='evaluation_error')
        filter_plan = {'eligible': False, 'filters': [], 'reason': 'period_catalog_unavailable'}
    _check_cancel(check_cancel)
    _verify_inventory_source(page, source, taxpayer_id)
    if filter_plan['eligible']:
        ready_response = None
        source = dict(source)
        source.pop('filter_reason', None)
        partitions = [
            {**source, 'list_filter': condition,
             'list_catalog_sha256': filter_plan['catalog_sha256'],
             'list_catalog_binding_sha256': filter_plan['catalog_binding_sha256'],
             'filter_mode': 'period-year-candidates'}
            for condition in filter_plan['filters']
        ]
        if filter_plan.get('catalog_source') == 'cached_facts':
            for partition in partitions:
                partition['filter_catalog_source'] = 'cached_facts'
        # Replace only the pending item. enumerate visits subsequent
        # partitions normally; progress and saved sources stay exact.
        return ready_response, filter_plan, partitions, source
    source['filter_reason'] = filter_plan['reason']
    return ready_response, filter_plan, None, source


def _inventory_source_entry(source):
    label = source['label']
    entry = {'status': label, 'total': None, 'scanned': 0, 'selected': 0, 'result': 'PARTIAL', 'note': source['url']}
    for field in ('list_filter', 'list_catalog_sha256', 'list_catalog_binding_sha256',
                  'filter_mode', 'filter_reason', 'filter_catalog_source'):
        if field in source:
            entry[field] = source[field]
    return entry


def _open_inventory_table(page, source, taxpayer_id, observer, ready_response, entry, saved_partition):
    response = (ready_response if ready_response is not None else
                _open_inventory_source(page, source, taxpayer_id, observer))
    entry['total'] = response['total']
    table = page.locator('.main-content table').first
    table.wait_for(state='visible', timeout=30000)
    container = table.element_handle().evaluate_handle('e=>e.closest("p-table")||e.parentElement')
    if entry['total']:
        before = observer.sequence
        size_options = {'max_page_size': saved_partition[0]} if saved_partition else {}
        if maximize_page_size(page, container, **size_options):
            response = observer.wait(before)
    return response, table, container


def _rewind_inventory_list(page, container, response, observer, max_pages, check_cancel):
    # Daftar tetap menyediakan Prev walaupun First tersembunyi.
    previous_selector = '.p-paginator-prev:not([disabled]):not(.p-disabled)'
    for _ in range(max_pages):
        _check_cancel(check_cancel)
        previous = _list_paginator(container, previous_selector)
        if not previous:
            break
        before = observer.sequence
        _click_table_paginator(previous, container, check_cancel)
        response = observer.wait(before)
    if _list_paginator(container, previous_selector):
        raise RuntimeError(f'List reset page limit {max_pages} reached')
    if response['first'] != 0:
        raise RuntimeError('List reset did not verify the first page')
    return response


def _inventory_page_metadata(page, table, response, staged, page_index, source, taxpayer_id,
                             npwp, year, basis, folder, audit_len, condition, check_cancel):
    direct_page = staged is not None and page_index > 0
    if direct_page:
        response, adapted = staged[page_index - 1]
        raw_name = f'{audit_len:04d}-{page_index + 1:04d}-{response["sequence"]:08d}.json'
        with (folder / 'listing-responses' / raw_name).open('xb') as handle:
            handle.write(response['body'])
        for row in adapted['rows']:
            row['source_identity']['body_file'] = 'listing-responses/' + raw_name
    else:
        if condition is not None:
            validate_partition_response(response, condition)
        adapted = _inventory_metadata(page, table, response, source, taxpayer_id,
                                      npwp, year, basis, page_index + 1, folder,
                                      audit_len, check_cancel)
    return direct_page, response, adapted


def _stage_inventory_direct_tail(observer, response, adapted, npwp, year, basis, taxpayer_id,
                                 source, saved_partition, max_pages, source_routes, entry,
                                 page_index, staged):
    if not (page_index == 0 and saved_partition and entry['total'] > saved_partition[0]):
        return staged
    filter_route = observer.request_filter
    observer.request_filter = None
    source_routes.close()
    try:
        verifier = DirectTailVerification(
            _ObserverReplyTransport(observer),
            scope=(npwp, year, basis, taxpayer_id),
            concurrency_bound=getattr(observer, 'direct_concurrency', 1),
            check_cancel=observer.check_cancel)
        with observer.direct_requests():
            staged, reason = verifier.verify(
                response, adapted, saved_partition, source, max_pages,
                observer.sequence)
    except (JsonSafetyError, UnicodeError):
        # Unverified direct data never reaches the browser inventory.
        staged, reason = None, 'invalid_response'
    finally:
        if filter_route is not None:
            observer.request_filter = source_routes.enter_context(filter_route)
    if reason == 'token_expired':
        # The session ends mid-tail: stop at the dispatch outcome, before any
        # page write, DOM fallback or paginator advance.
        raise SessionExpiring('session_expiring')
    if reason == 'authorization_rejected':
        # A confirmed 401/403 is an access refusal, not a fallback condition.
        raise PortalAccessBlocked('authorization_rejected')
    observer._check_state()
    entry['direct_pagination']['reason'] = reason
    if staged:
        observer.sequence += len(staged)
        entry['direct_pagination'] = {'result': 'direct_api', 'pages': len(staged),
                                      'reason': 'exact_match'}
    return staged


def _resolve_inventory_page_rows(table, response, adapted, taxpayer_id, entry, page_index,
                                 direct_page, condition, check_cancel):
    entry['requested_source'] = 'json-first'
    if adapted['eligible']:
        page_rows = adapted['rows']
        entry['used_source'] = 'json' if entry.get('used_source', 'json') == 'json' else 'mixed-pages'
    else:
        _check_cancel(check_cancel)
        grid = table.evaluate(TABLE_JS)
        if len(grid['rows']) != len(response['rows']):
            raise RuntimeError('Return-list DOM row count does not match the UI response')
        identifiers = validate_inventory_rows(response['rows'], taxpayer_id)
        page_rows = [{'record_id': identifier, 'meta': dict(zip(grid['headers'], values))}
                     for identifier, values in zip(identifiers, grid['rows'])]
        entry['used_source'] = 'dom-fallback' if entry.get('used_source', 'dom-fallback') == 'dom-fallback' else 'mixed-pages'
        entry['fallback_reason'] = adapted['reason']
    entry.setdefault('metadata_pages', []).append({
        'page': page_index + 1, 'used_source': (
            'json-direct' if direct_page else 'json' if adapted['eligible'] else 'dom-fallback'),
        'reason': adapted['reason'], 'sequence': response['sequence'],
    })
    if condition is not None and not direct_page:
        entry['metadata_pages'][-1]['filter_rewrite'] = response['binding']['filter_rewrite']
    return page_rows


def _select_inventory_batch(page_rows, seen_ids, errors, label, year, basis, source,
                            condition, response, page_index, check_cancel):
    batch = []
    for position, page_row in enumerate(page_rows):
        _check_cancel(check_cancel)
        identifier = page_row['record_id']
        if identifier in seen_ids:
            raise RuntimeError('Repeated SPT identifier; pagination cannot be certified')
        seen_ids.add(identifier)
        meta = page_row['meta']
        try:
            selected = in_scope(meta, year, basis)
        except ValueError as exc:
            errors.append({'object': label + '/' + identifier, 'message': str(exc)})
            continue
        if selected:
            record = {'key': urlparse(source['url']).path + '/' + identifier,
                      'record_id': identifier, 'meta': meta, 'source_status': label,
                      'list_url': source['url'], 'list_page': page_index + 1, 'row_position': position,
                      'list_page_size': response['page_size'],
                      'capture_complete': False, 'sections': []}
            if condition is not None:
                record['list_filter'] = condition
                record['list_catalog_sha256'] = source['list_catalog_sha256']
                record['list_catalog_binding_sha256'] = source['list_catalog_binding_sha256']
                record['list_page_size'] = response['binding']['request']['Rows']
            for field in ('source_identity', 'source_fields'):
                if field in page_row:
                    record[field] = page_row[field]
            batch.append(record)
    return batch


def _write_inventory_batch(batch_path, batch, check_cancel):
    with batch_path.open('a', encoding='utf-8') as handle:
        for record in batch:
            _check_cancel(check_cancel)
            handle.write(json.dumps(record, ensure_ascii=False) + '\n')


def _advance_inventory_page(page, container, observer, response, entry, staged, page_index,
                            max_pages, check_cancel):
    if staged:
        if page_index == len(staged):
            return response, True
        return response, False
    next_button = _list_paginator(container, '.p-paginator-next:not([disabled]):not(.p-disabled)')
    if not next_button:
        return response, True
    if page_index + 1 == max_pages:
        raise RuntimeError(f'List page limit {max_pages} reached')
    before = observer.sequence
    _click_table_paginator(next_button, container, check_cancel)
    response = observer.wait(before)
    if response['total'] != entry['total']:
        raise RuntimeError('Source list changed during capture; rerun with a new output folder')
    return response, False


def _capture_inventory_page(page, table, container, response, page_index, source,
                            taxpayer_id, observer, npwp, year, basis, folder, batch_path,
                            max_pages, on_progress, sources, audit_len, condition,
                            saved_partition, pilot_pages, seen_ids, errors, entry,
                            source_routes, staged_holder, check_cancel):
    staged = staged_holder[0]
    direct_page, response, adapted = _inventory_page_metadata(
        page, table, response, staged, page_index, source, taxpayer_id, npwp, year,
        basis, folder, audit_len, condition, check_cancel)
    staged = _stage_inventory_direct_tail(
        observer, response, adapted, npwp, year, basis, taxpayer_id, source,
        saved_partition, max_pages, source_routes, entry, page_index, staged)
    staged_holder[0] = staged
    page_rows = _resolve_inventory_page_rows(
        table, response, adapted, taxpayer_id, entry, page_index, direct_page, condition,
        check_cancel)
    if pilot_pages is not None:
        pilot_pages.append((response.get('direct_request'), response['total'],
                            tuple(row['record_id'] for row in page_rows)))
    entry['scanned'] += len(page_rows)
    if on_progress:
        on_progress({'completed': audit_len - 1, 'total': len(sources), 'scanned': entry['scanned']})
    batch = _select_inventory_batch(
        page_rows, seen_ids, errors, source['label'], year, basis, source, condition,
        response, page_index, check_cancel)
    entry['selected'] += len(batch)
    _write_inventory_batch(batch_path, batch, check_cancel)
    response, done = _advance_inventory_page(
        page, container, observer, response, entry, staged, page_index, max_pages, check_cancel)
    return response, done


def _capture_inventory_pages(page, table, container, response, source, taxpayer_id, observer,
                             npwp, year, basis, folder, batch_path, max_pages, on_progress,
                             sources, audit_len, condition, saved_partition, pilot_pages,
                             errors, entry, source_routes, staged_holder, check_cancel):
    seen_ids = set()
    for page_index in range(max_pages):
        _check_cancel(check_cancel)
        if getattr(observer, 'expiring', False):
            # A mid-run token expiry stops the capture early with a fixed reason.
            raise SessionExpiring('session_expiring')
        if response['total'] != entry['total']:
            raise RuntimeError('Source list changed during capture; rerun with a new output folder')
        response, done = _capture_inventory_page(
            page, table, container, response, page_index, source, taxpayer_id,
            observer, npwp, year, basis, folder, batch_path, max_pages, on_progress,
            sources, audit_len, condition, saved_partition, pilot_pages, seen_ids, errors,
            entry, source_routes, staged_holder, check_cancel)
        if done:
            break
    return staged_holder[0]


def _finish_inventory_source(page, entry, source, condition, year, basis, filter_plan):
    if entry['scanned'] != entry['total']:
        raise RuntimeError(f"Source total {entry['total']} != scanned {entry['scanned']}")
    if condition is not None:
        diagnostics.record('catalog.checkpoint', catalog_stage='recheck')
        # Filtered completeness needs a currently verified catalog: an
        # absent live catalog proves nothing, and cached facts only guide
        # the filter, never certify coverage of codes they cannot see.
        # The whole freshly derived plan must equal the plan actually
        # used, so a fact set missing one condition cannot silently
        # narrow the enumeration while its copied fingerprint still
        # matches the live catalog.
        current_plan = plan_year_filters(read_period_catalog(page), year, basis)
        if (not current_plan['eligible'] or
                current_plan.get('catalog_binding_sha256') != source['list_catalog_binding_sha256']
                or current_plan['filters'] != filter_plan['filters']):
            raise JsonSafetyError('Period catalog changed during filtered inventory')
    entry['result'] = 'RECONCILED'


def _capture_inventory_source(page, source, taxpayer_id, observer, npwp, year, basis, folder,
                              batch_path, max_pages, on_progress, sources, audit, errors,
                              entry, ready_response, saved_partition, pilot_pages, baseline,
                              direct_pagination_pilot, direct_pagination_baseline,
                              direct_pagination_auto, check_cancel, filter_plan):
    staged_holder = [None]
    if direct_pagination_baseline is not None or direct_pagination_auto:
        entry['direct_pagination'] = {'result': 'dom_fallback', 'pages': 0,
                                      'reason': 'baseline_unavailable' if baseline is None
                                      else 'partition_unverified' if not saved_partition
                                      else 'page_shape_mismatch'}
    source_routes = ExitStack()
    try:
        condition = source.get('list_filter')
        if condition is not None:
            observer.request_filter = source_routes.enter_context(
                InventoryFilterRoute(page, taxpayer_id, condition, check_cancel=check_cancel))
        response, table, container = _open_inventory_table(
            page, source, taxpayer_id, observer, ready_response, entry, saved_partition)
        response = _rewind_inventory_list(page, container, response, observer, max_pages, check_cancel)
        if (direct_pagination_baseline is not None or direct_pagination_auto) and entry['total'] <= response['page_size']:
            entry['direct_pagination'] = {'result': 'not_needed', 'pages': 0}
        staged_holder[0] = _capture_inventory_pages(
            page, table, container, response, source, taxpayer_id, observer, npwp, year,
            basis, folder, batch_path, max_pages, on_progress, sources, len(audit),
            condition, saved_partition, pilot_pages, errors, entry, source_routes,
            staged_holder, check_cancel)
        _finish_inventory_source(page, entry, source, condition, year, basis, filter_plan)
        container.dispose()
    except CaptureCancelled:
        raise
    except Exception as exc:
        _refuse_confirmed_portal_block(page, check_cancel, stage='inventory', point='inventory_failure')
        diagnostics.record('capture.partial', level='WARNING', error=exc)
        message = _capture_failure_message(exc)
        errors.append({'object': source['label'], 'message': message})
        print(f"Inventory partial: {source['label']}: {message}", flush=True)
    finally:
        observer.request_filter = None
        source_routes.close()
    staged = staged_holder[0]
    # Desktop auto mode seeds pilot proof from any reconciled multi-page
    # json partition: proof is parity between the browser traversal and
    # the same in-page direct reads, regardless of caller flags.
    seed = (direct_pagination_auto and pilot_pages and len(pilot_pages) > 1
            and entry['result'] == 'RECONCILED' and entry.get('used_source') == 'json')
    if staged is None and (direct_pagination_pilot or seed) and pilot_pages is not None:
        entry['direct_pagination_pilot'] = (
            observer.compare_direct_pages(pilot_pages, taxpayer_id) if entry['result'] == 'RECONCILED'
            else {'result': 'not_compared', 'reason': 'baseline_partial', 'compared_pages': 0})
    (folder / ('inventory-' + str(len(audit)) + '.json')).write_text(json.dumps(entry, ensure_ascii=False, indent=2), encoding='utf-8')
    if on_progress:
        on_progress({'completed': len(audit), 'total': len(sources), 'scanned': entry['scanned']})


def _load_inventory_records(batch_path, audit):
    # Agregasikan batch tersimpan; bukti jumlah berasal dari data, bukan pesan log.
    records = [json.loads(line) for line in batch_path.read_text(encoding='utf-8').splitlines() if line]
    keys = [r['key'] for r in records]
    if len(keys) != len(set(keys)) or len(records) != sum(e['selected'] for e in audit):
        raise RuntimeError('Checkpoint reconciliation failed: duplicate identifiers or selected-count mismatch')
    return records


def _inventory_period_catalog(page, records, year, check_cancel):
    period_catalog = None
    periods_by_id = {}
    period_conflict = False
    for record in records:
        value = record['meta'].get('Masa Pajak', '')
        previous = periods_by_id.setdefault(record['record_id'], value)
        if previous != value:
            period_conflict = True
    if period_conflict:
        # Observe only the already loaded cache; do not refresh source pages or
        # reinterpret literal metadata when independent evidence is unavailable.
        _check_cancel(check_cancel)
        diagnostics.record('catalog.checkpoint', catalog_stage='reconciliation')
        try:
            period_catalog = read_period_catalog(page)
        except Exception:
            diagnostics.record('catalog.validation', catalog_reason='evaluation_error')
        _check_cancel(check_cancel)
    return period_catalog


def _deduplicate_inventory_records(records, period_catalog, year, folder, audit, check_cancel):
    unique = deduplicate_inventory(records, period_catalog=period_catalog, year=year)
    _check_cancel(check_cancel)
    if any('period_equivalence' in record for record in unique):
        # Private job evidence is exclusive: never overwrite an earlier snapshot.
        with (folder / 'period-catalog-reconciliation.json').open('x', encoding='utf-8') as handle:
            json.dump(period_catalog, handle, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
        _check_cancel(check_cancel)
    if len(unique) != len(records):
        audit.append({'status': 'Deduplicatie / Deduplikasi', 'total': len(records), 'scanned': len(unique), 'selected': len(unique),
                      'result': 'RECONCILED', 'note': 'Same RecordId appears in multiple status lists. Retained once; all source occurrences preserved. Distinct amendments retain distinct identifiers.'})
    return unique


def _observe_inventory_after_cache(page, year, basis, check_cancel, *, filter_plan=None, folder=None):
    # Observe late cache availability before the selection deadline starts.
    # This never replans filters or changes the already reconciled inventory.
    # An eligible plan additionally proves fresh filter facts for the next
    # run; an absent live catalog proves nothing and writes nothing.
    if basis == 'period':
        _check_cancel(check_cancel)
        diagnostics.record('catalog.checkpoint', catalog_stage='after_inventory')
        try:
            plan = plan_year_filters(read_period_catalog(page), year, basis)
            # Only a live-proven plan refreshes the evidence. A cached
            # plan re-persisted here would propagate stale facts forever.
            proven = filter_plan if (filter_plan is not None and filter_plan.get('eligible')
                                     and filter_plan.get('catalog_source') != 'cached_facts') else plan
            if folder is not None and proven.get('eligible'):
                facts = cached_year_filters(proven, year)
                if facts is not None:
                    _write_cached_year_facts(folder, facts)
        except CaptureCancelled:
            raise
        except Exception:
            diagnostics.record('catalog.validation', catalog_reason='evaluation_error')
        _check_cancel(check_cancel)


def _write_cached_year_facts(folder, facts):
    # Private run evidence only; exclusive create, never overwrite a snapshot.
    path = Path(folder) / 'period-catalog-cache.json'
    try:
        with path.open('x', encoding='utf-8') as handle:
            json.dump(facts, handle, ensure_ascii=False, sort_keys=True,
                      allow_nan=False)
    except FileExistsError:
        pass  # Exclusive create: the earlier snapshot in this private job stays authoritative.


def _reconcile_inventory(page, folder, batch_path, audit, sources, errors, npwp, year,
                         basis, taxpayer_name, check_cancel, *, filter_plan=None):
    records = _load_inventory_records(batch_path, audit)
    period_catalog = _inventory_period_catalog(page, records, year, check_cancel)
    unique = _deduplicate_inventory_records(records, period_catalog, year, folder, audit, check_cancel)
    result = {'npwp': npwp, 'year': year, 'year_basis': basis, 'taxpayer_name': taxpayer_name,
              'records': unique, 'audit': audit, 'errors': errors, 'sources': sources,
              'scope_description': 'Hanya SPT Dilaporkan dalam tahun pilihan; seluruh jenis dan pembetulan yang teramati pada daftar tersebut.',
              'inventory_complete': bool(sources) and not errors and all(e['result'] == 'RECONCILED' for e in audit)}
    (folder / 'inventory.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    _observe_inventory_after_cache(page, year, basis, check_cancel,
                                   filter_plan=filter_plan, folder=folder)
    return result


def _collect_inventory(page, npwp, year, basis, folder, max_pages, on_progress, check_cancel,
                       *, direct_pagination_pilot=False, direct_pagination_baseline=None,
                       direct_pagination_auto=False, direct_concurrency=1, cached_catalog_facts=None):
    """Collect the inspected same-taxpayer submitted list into a private run.

    Keep literal metadata, owned pagination and original response evidence in
    folder. Unproved catalog planning retains a full scan. Stop propagates;
    failed or limited enumeration remains PARTIAL. This does not certify
    SPT detail, MPN, financial PDF or publication completion."""
    _check_cancel(check_cancel)
    npwp, year = validate_scope(npwp, year)
    baseline = _direct_baseline(direct_pagination_baseline, npwp, year, basis)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    batch_path = folder / 'inventory-batches.jsonl'
    if batch_path.exists():
        raise FileExistsError(f'Use a new output directory; checkpoint already exists: {batch_path}')
    batch_path.touch()
    row, taxpayer_name = _open_taxpayer_search(page, npwp, check_cancel)
    observer = ListObserver(page, check_cancel=check_cancel)
    observer.direct_pagination_pilot = direct_pagination_pilot or direct_pagination_auto or baseline is not None
    observer.direct_concurrency = max(1, min(4, int(direct_concurrency)))
    errors, audit = [], []
    try:
        taxpayer_id, sources = _bind_submitted_taxpayer(page, row, observer, check_cancel)
        filter_plan, retry_missing_catalog = _initial_inventory_filter_plan(
            page, year, basis, check_cancel, cached_catalog_facts)
        sources = _plan_inventory_sources(sources, filter_plan)
        for source_index, source in enumerate(sources):
            _check_cancel(check_cancel)
            ready_response = None
            submitted = (urlparse(source['url']).path.startswith('/returnsheets/id-ID/submitted-returnsheets/')
                         and source['label'] == 'SPT Dilaporkan')
            if retry_missing_catalog and submitted:
                retry_missing_catalog = False
                ready_response, filter_plan, partitions, recovered_source = _recover_inventory_catalog(
                    page, source, taxpayer_id, observer, npwp, year, basis, filter_plan,
                    check_cancel, cached_catalog_facts)
                if partitions is not None:
                    sources[source_index:source_index + 1] = partitions
                    source = sources[source_index]
                else:
                    source = recovered_source
            print(f"Inventory: {source['label']}", flush=True)
            entry = _inventory_source_entry(source)
            audit.append(entry)
            pilot_pages = [] if submitted and (direct_pagination_pilot or direct_pagination_auto) else None
            saved_partition = _saved_direct_partition(baseline, source, len(audit) - 1) if submitted else None
            _capture_inventory_source(
                page, source, taxpayer_id, observer, npwp, year, basis, folder, batch_path,
                max_pages, on_progress, sources, audit, errors, entry, ready_response,
                saved_partition, pilot_pages, baseline, direct_pagination_pilot,
                direct_pagination_baseline, direct_pagination_auto, check_cancel, filter_plan)
    finally:
        observer.close()
    return _reconcile_inventory(
        page, folder, batch_path, audit, sources, errors, npwp, year, basis,
        taxpayer_name, check_cancel, filter_plan=filter_plan)


def open_return_readonly(page, row, taxpayer_id, record_id=None, *,
                         json_capture=None, verify_source=None):
    """Buka satu kontrol View yang dikenali dan verifikasi asal detailnya.

    Returns the opened page, whether it was a new tab, and the exact URL
    string verified for this return. That verified route is the baseline for
    every later detail traversal check, never a later live URL read.
    """
    # Hanya tombol View persis yang telah diamati; jangan menebak aksi baris lain.
    view = row.locator('button[id=ViewButton]')
    if view.count() != 1:
        raise RuntimeError('No unique supported View control; refusing to click other row actions')
    opened = []
    callback = lambda tab: opened.append(tab)
    previous_url = page.url
    page.on('popup', callback)
    verified = False
    inspected_view = None
    try:
        inspected_view = view.element_handle()
        if inspected_view is None:
            raise RuntimeError('The inspected View control is unavailable; refusing capture')
        begin_view = getattr(json_capture, 'begin_readonly_view', None)
        if callable(begin_view):
            begin_view()
        if verify_source is not None:
            verify_source()
        inspected_view.click()
        deadline = time.monotonic() + 20
        while not opened and page.url == previous_url:
            if time.monotonic() > deadline:
                raise RuntimeError('View did not open a return; unsupported document or permission failure')
            page.wait_for_timeout(100)
        if len(opened) > 1:
            raise RuntimeError('View opened multiple tabs; return provenance is ambiguous')
        detail = opened[0] if opened else page
        detail.wait_for_load_state('domcontentloaded', timeout=60000)
        verified_url = detail.url
        verify_detail_url(verified_url, taxpayer_id, record_id)
        if json_capture is not None:
            json_capture.bind_detail_page(detail)
        verified = True
        return detail, bool(opened), verified_url
    finally:
        if inspected_view is not None:
            try:
                inspected_view.dispose()
            except Exception:  # nosec B110 - Owned cleanup is best effort; preserve the original outcome.
                pass  # Cleanup cannot replace Stop or the originating failure.
        page.remove_listener('popup', callback)
        if not verified:
            for tab in opened:
                try:
                    tab.close()
                except Exception:  # nosec B110 - Owned cleanup is best effort; preserve the original outcome.
                    pass  # Pertahankan error navigasi jika popup sudah ditutup.


def observe_corporate_forms(page, record, scope, capture, **kwargs):
    from coretax_corporate import observe_forms
    return observe_forms(page, record, scope, capture, approved_digest=CIT_SOURCE_SHA256, **kwargs)


def capture_financial_detail(page, **kwargs):
    from coretax_corporate import capture_financial
    return capture_financial(page, **kwargs)


def _check_corporate_request_identities(observations, record, scope):
    from coretax_corporate import GRID_ROLES
    from coretax_json import CORPORATE_L11A_GRID_URLS
    grid_paths = {'/returnsheet/api/loadcit/' + suffix
                  for roles in GRID_ROLES.values() for _, suffix, _ in roles}
    grid_paths.update(('/returnsheet/api/loadcit/l3-table-b-grid',
                       '/returnsheet/api/loadcit/l3-table-b-grid/footer'))
    grid_paths.update(urlparse(url).path for url in CORPORATE_L11A_GRID_URLS)
    period = record.get('source_fields', {}).get('TaxPeriodCode')
    expected_year = period[-4:] if isinstance(period, str) and re.search(r'[0-9]{4}$', period) else None
    if expected_year is None and scope[2] == 'period':
        expected_year = str(scope[1])
    for item in observations:
        url = item['url']
        if not trusted_origin(url):
            continue
        path = urlparse(url).path
        if path == '/returnsheet/api/prefillreturnsheet/corporate-income':
            field = 'RecordId'
        elif path in grid_paths:
            field = 'ReturnSheetRecordId'
        else:
            continue
        request_data = item.get('request_json')
        if not isinstance(request_data, dict):
            continue
        # Missing evidence grants no JSON eligibility. Explicit contradictions
        # remain fatal even when the build/forms or response MIME are unknown.
        if field in request_data:
            value = request_data[field]
            if type(value) is not str or value != record['record_id']:
                raise JsonSafetyError('Known corporate request contradicts selected return')
        if (path == '/returnsheet/api/loadcit/l4-table-a-grid'
                and expected_year is not None and 'PeriodYear' in request_data):
            value = request_data['PeriodYear']
            if type(value) is not str or value != expected_year:
                raise JsonSafetyError('Known corporate request contradicts selected period')


def _identity_checked_packets(packets, record, scope):
    from coretax_json import (_corporate_json, _corporate_primary,
                              _corporate_selected, _UnsupportedMetadata)
    selected = _corporate_selected(record, scope)
    for packet in packets:
        url = packet['context']['url']
        if (trusted_origin(url) and urlparse(url).path ==
                '/returnsheet/api/prefillreturnsheet/corporate-income'):
            envelope = _corporate_json(packet['body'])
            payload = envelope.get('Payload') if isinstance(envelope, dict) else None
            if isinstance(payload, dict):
                try:
                    # Negative identity checks do not grant UI coverage. In
                    # particular, unknown builds cannot hide a known TIN/ID clash.
                    _corporate_primary(payload, record, selected, scope, [], {})
                except _UnsupportedMetadata:
                    # Missing coverage permits fallback, never identity clashes.
                    pass
        yield packet


def _report_attachment_fallback(capture, corporate, masa=False, check_cancel=None):
    if corporate:
        if not getattr(capture, 'l3b_api_first', False):
            return False
        l3b_active = bool(getattr(capture, '_l3b_api_attempted', False)
                         or getattr(capture, '_l3b_api_progress_reported', False))
        reviewed_active = bool(getattr(capture, '_reviewed_grid_progress_reported', False))
        # Emit a reset only after an actual direct attempt/progress event. Earlier
        # tab refusals and complete DOM fallbacks must not leave stale progress.
        if not (l3b_active or reviewed_active):
            return False
        _check_cancel(check_cancel)
        last_family = getattr(capture, '_corporate_last_progress_family', None)
        reviewed_reporter = getattr(capture, 'report_reviewed_grid_fallback', None)
        if (last_family == 'reviewed_grid' and reviewed_active
                and callable(reviewed_reporter)):
            reviewed_reporter()
            return True
        if l3b_active:
            capture.report_attachment_fallback()
            return True
        if reviewed_active and callable(reviewed_reporter):
            reviewed_reporter()
            return True
        return False
    if masa and getattr(capture, 'masa_api_first', False):
        reporter = getattr(capture, 'report_masa_attachment_fallback', None)
        if callable(reporter):
            _check_cancel(check_cancel)
            reporter()
            return True
    return False


def _attachment_fallback_progress(capture, corporate, masa=False, check_cancel=None):
    if not _report_attachment_fallback(capture, corporate, masa, check_cancel):
        return None
    if not corporate:
        return None  # Masa may reset, but DOM page counts belong to L3-B only.
    reporter = getattr(capture, 'report_attachment_dom_progress', None)
    return reporter if callable(reporter) else None


def _masa_direct_detail_fields(manifest, detail_source, source_used, source_reason):
    fields = {'source_requested': detail_source, 'source_used': source_used,
              'source_reason': source_reason}
    masa_direct = manifest.get('masa_direct') if isinstance(manifest, dict) else None
    if isinstance(masa_direct, dict):
        fields.update(
            masa_direct_gate=masa_direct.get('last_gate'),
            masa_direct_attempted_endpoints=masa_direct.get('attempted_endpoints'),
            masa_direct_quarantine_reason=masa_direct.get('quarantine_reason'),
            masa_direct_quarantined_endpoints=masa_direct.get('quarantined_endpoints'),
            masa_direct_reacquire_attempted_endpoints=masa_direct.get('reacquire_attempted_endpoints'),
            masa_direct_reacquired_endpoints=masa_direct.get('reacquired_endpoints'),
            masa_direct_completed_endpoints=masa_direct.get('completed_endpoints'),
            masa_direct_pages=masa_direct.get('pages'),
            masa_direct_total=masa_direct.get('total'))
    return fields


def _detail_source_eligibility(corporate, masa, forms, manifest, decoded):
    eligible = ((corporate or masa) and forms is not None and manifest['complete']
                and decoded['eligible'] and decoded['coverage']['complete'])
    # Projection completeness is a truth value independent of custody/coverage:
    # a complete custody capture whose sections still carry an unprojected form
    # is not a native source, but the coverage refusal category stays distinct.
    # None means the projection was never evaluated (custody/coverage refused).
    projection_complete = None
    if eligible and corporate:
        # Capture completeness is not template completeness: a form that still
        # carries the generic payload dump was never projected into the
        # worksheet, so the complete DOM capture must keep the output.
        from coretax_json import has_audit_dump_tables
        projection_complete = (_corporate_projection_containers_valid(decoded)
            and not has_audit_dump_tables(decoded['sections'], provenance=decoded['provenance']))
        if not projection_complete:
            eligible = False
        # D: the contract must hold, not merely the structure. A build nobody
        # reviewed can satisfy the structural probe and still project fewer
        # sections than the observed forms declare; that is a fail-open, so it
        # falls back to DOM instead of being admitted.
        if eligible and not _corporate_contract_complete(forms=forms, decoded=decoded):
            eligible = False
        if eligible and (not _corporate_registry_complete(forms=forms, decoded=decoded)
                         or not _reviewed_corporate_field_contracts_complete(forms=forms, decoded=decoded)):
            projection_complete = False
            eligible = False
    return eligible, projection_complete


def _dom_fallback_refusal(page, record, manifest):
    """Return the DOM-fallback refusal, or None when the live page is safe."""
    page_closed = False
    try:
        page_closed = bool(page.is_closed())
    except Exception:
        page_closed = True
    try:
        if 'binding-lost' in manifest.get('reasons', []):
            raise RuntimeError('Detail page binding lost before DOM fallback; refused')
        if page_closed:
            raise RuntimeError('Detail page is closed; DOM fallback refused')
        verify_detail_url(page.url, list_taxpayer_id(record['list_url']),
                          record['record_id'])
    except RuntimeError as exc:
        return exc
    return None


def _hybrid_source_and_refusal(eligible, strict, page, record, manifest, check_cancel):
    if eligible:
        return 'json', None
    _refuse_confirmed_portal_block(page, check_cancel, stage='details', point='before_dom_fallback')
    if strict:
        return 'none', None
    refusal = _dom_fallback_refusal(page, record, manifest)
    return ('none' if refusal is not None else 'dom'), refusal


def _refused_hybrid_dom_result(page, manifest, audit, refusal):
    """Build the settled PARTIAL result after refusing DOM fallback."""
    result = {'sections': [], 'capture_complete': False, 'attachments': [],
              'errors': [{'object': 'Detail DOM',
                          'message': 'Detail page binding lost before DOM fallback; return not recaptured.'}],
              'detail_url': manifest.get('detail_url') or page.url,
              'detail_source': audit}
    diagnostics.record('capture.partial', level='WARNING', error=refusal)
    return result


def _hybrid_detail(page, record, scope, folder, capture, max_pages, check_cancel, *, detail_source='json-first',
                   verified_route=None):
    if detail_source not in ('json-first', 'json-only'):
        raise ValueError('JSON detail capture requires json-first or json-only')
    if detail_source == 'json-only' and record['meta'].get('Jenis Pajak') != 'PPh Badan':
        raise ValueError('json-only is restricted to PPh Badan details')
    from coretax_json import adapt_corporate_detail
    if not isinstance(verified_route, str):
        verified_route = getattr(page, 'url', None)
        if not isinstance(verified_route, str):
            verified_route = None
    corporate = record['meta'].get('Jenis Pajak') == 'PPh Badan'
    masa = record['meta'].get('Jenis Pajak') in ('PPN', 'PPh Pasal 21/26', 'PPh Unifikasi')
    if masa:
        from coretax_masa_json import adapt_masa_detail, check_masa_request_identities
        if record['meta'].get('Jenis Pajak') == 'PPh Pasal 21/26':
            from coretax_pph21_observer import observe_pph21_forms as observe_masa_forms
        else:
            from coretax_masa_observer import observe_masa_forms
        check_masa_request_identities(capture.request_observations(), record, scope)
    if corporate:
        _check_corporate_request_identities(capture.request_observations(), record, scope)
    with diagnostics.measure('json_observe'):
        forms = observe_corporate_forms(page, record, scope, capture,
            max_pages=max_pages, check_cancel=check_cancel) if corporate else None
        if masa:
            forms = observe_masa_forms(page, record, scope, capture,
                max_pages=max_pages, check_cancel=check_cancel)
    observations = capture.request_observations()
    if masa:
        check_masa_request_identities(observations, record, scope)
    if corporate:
        _check_corporate_request_identities(observations, record, scope)
    if any(item.get('status') in (401, 403) for item in observations):
        raise JsonSafetyError('Detail HTTP authorization was rejected')
    # Pre-drain detached checks already ran above (observations). Post-drain
    # checks here use detached metadata only and never consult the live page;
    # foreign identity evidence stays fatal even on a binding-lost attempt.
    manifest = capture.drain(check_cancel=check_cancel)
    post_observations = capture.request_observations()
    if masa:
        check_masa_request_identities(post_observations, record, scope)
    if corporate:
        _check_corporate_request_identities(post_observations, record, scope)
    if any(item.get('status') in (401, 403) for item in post_observations):
        raise JsonSafetyError('Detail HTTP authorization was rejected')
    # Kegagalan privasi atau identitas menghentikan jalur hybrid; hasil DOM
    # tidak boleh menutupi bukti sumber yang sudah dinyatakan tidak aman.
    if any(reason in manifest['reasons'] for reason in (
            'secret-body', 'secret-request', 'invalid-json', 'response-source-mismatch',
            'request-context-unavailable', 'authorization-rejected')):
        raise JsonSafetyError('Detail JSON privacy or source verification failed')
    bodies = capture.iter_bodies(check_cancel=check_cancel)
    totals = dict(getattr(capture, 'l9_verified_totals', {})) if corporate else {}
    if corporate:
        bodies = _identity_checked_packets(bodies, record, scope)
        bodies = _track_l9_original_totals(bodies, record, scope, manifest.get('detail_url'), totals)
    financial_hints = []
    with diagnostics.measure('json_project'):
        decoded = adapt_corporate_detail(bodies, record=record, scope=scope,
                                         observed_forms=forms or [],
                                         accept_financial_statement=financial_hints.append) if corporate else None
        if masa:
            decoded = adapt_masa_detail(bodies, record=record, scope=scope, observed_forms=forms or [])
        if corporate and decoded is not None:
            # A portal-side informational rejection is not a capture failure and
            # must not change eligibility; it must still be visible.
            _record_informational_failures(decoded)
    if not corporate and not masa:
        for packet in bodies:
            _check_cancel(check_cancel)
            if packet['context']['status'] in (401, 403):
                raise JsonSafetyError('Detail HTTP authorization was rejected')
    _check_cancel(check_cancel)
    # Pilihan sumber berlaku untuk seluruh SPT agar form JSON yang belum lengkap
    # tidak dicampur dengan sebagian nilai DOM dan dianggap satu capture utuh.
    eligible, projection_complete = _detail_source_eligibility(
        corporate, masa, forms, manifest, decoded)
    source_reason = _detail_source_reason(eligible=eligible, corporate=corporate, masa=masa,
                                          forms=forms, manifest=manifest, decoded=decoded,
                                          projection_complete=projection_complete)
    strict = detail_source == 'json-only'
    source_used, refusal = _hybrid_source_and_refusal(
        eligible, strict, page, record, manifest, check_cancel)
    detail_source_fields = _masa_direct_detail_fields(
        manifest, detail_source, source_used, source_reason)
    diagnostics.record('detail.source', **detail_source_fields)
    audit = {'version': 1, 'requested': detail_source, 'used': source_used,
             'source_reason': source_reason, 'capture': manifest}
    if decoded is not None:
        audit.update(coverage=decoded['coverage'], json=decoded['provenance'])
    audit['projection'] = {'complete': projection_complete}
    pdf_options = {}
    if len(financial_hints) == 1 and financial_hints[0]['document_url'] == manifest.get('detail_url'):
        pdf_options['financial_statement'] = financial_hints[0]
    if eligible:
        if corporate:
            # Preserve the exact observer bindings, not an inventory inferred
            # from the resulting worksheet. Resume replays these against the
            # held manifest and re-runs both completeness gates.
            audit['corporate_registry'] = {'version': 1, 'forms': forms,
                'manifest_sha256': manifest.get('manifest_sha256')}
            result = capture_financial_detail(
                page, record=record, folder=folder, check_cancel=check_cancel, **pdf_options)
        else:
            result = {'detail_url': verified_route or page.url, 'capture_complete': True, 'errors': [], 'attachments': []}
        result['sections'] = decoded['sections']
        audit['reason'] = ('verified_native_corporate_source' if corporate else
                           'verified_native_ppn_source' if record['meta'].get('Jenis Pajak') == 'PPN'
                           else 'verified_native_unifikasi_source' if record['meta'].get('Jenis Pajak') == 'PPh Unifikasi'
                           else 'verified_native_pph21_source')
    else:
        audit['reason'] = (decoded['reason'] if decoded is not None and not decoded['eligible']
                           else 'unsupported_observed_forms_or_capture')
        if strict:
            # Never upgrade incomplete/unsupported JSON by reading DOM values.
            # Preserve the audited JSON body manifest for diagnosis and resume.
            # Keep the held bound URL so checkpoint replay matches the
            # capture manifest exactly; never store a navigated live URL.
            result = {'sections': [], 'capture_complete': False, 'attachments': [],
                      'detail_url': verified_route or manifest.get('detail_url') or page.url,
                      'errors': [{'object': 'Detail JSON',
                                  'message': 'Verified JSON detail is incomplete; DOM fallback disabled.'}]}
        elif refusal is not None:
            # DOM fallback reads the live page. Refuse closed/unowned pages,
            # foreign URLs, and every binding-lost manifest: URL alone cannot
            # prove the original selected document is still bound (a closed
            # page keeps its last URL; a remounted same-URL page is a new
            # document). Recovery goes through the collector's verified View
            # boundary on a fresh attempt; here the record stays PARTIAL
            # with used='none' and later records continue.
            return _refused_hybrid_dom_result(page, manifest, audit, refusal)
        else:
            dom_progress = _attachment_fallback_progress(capture, corporate, masa, check_cancel)
            options = {'l9_expected_totals': totals} if totals else {}
            if dom_progress is not None:
                options['on_l3b_dom_progress'] = dom_progress
            result = capture_detail(page, max_pages=max_pages, check_cancel=check_cancel,
                                    record=record, folder=folder, expected_route=verified_route,
                                    **options, **pdf_options)
            _reconcile_l9_dom(result, totals)
    result['detail_source'] = audit
    return result


def _atomic_checkpoint(path, value):
    from coretax_pdf import _directories
    from spt_desktop.output_windows import DirectoryGuard
    path = Path(path).absolute()
    bounded = path.name == 'run.json'
    payload = (None if bounded
               else json.dumps(value, ensure_ascii=False, indent=2).encode('utf-8'))
    temporary = path.with_name(path.name + '.' + uuid4().hex + '.tmp')
    created = None
    with DirectoryGuard() as guard:
        guard.include(_directories(path.parent))
        try:
            with temporary.open('xb') as stream:
                info = os.fstat(stream.fileno())
                created = (info.st_dev, info.st_ino)
                if bounded:
                    coretax_run_json.write_run_json(stream, value)
                else:
                    stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            # Hanya inode sementara milik penulisan ini yang boleh dibersihkan;
            # penggantian nama oleh proses lain tidak memberi hak menghapusnya.
            if created is not None and temporary.exists():
                current = temporary.lstat()
                if (current.st_dev, current.st_ino) == created:
                    temporary.unlink()


def _revalidate_corporate_checkpoint(saved, record, scope, audit, packets):
    """No historical native checkpoint is grandfathered into COMPLETE.

    A binding inventory is a saved observation, not new source authority.
    Rebuild the projection from held original packets under the current
    adapter and registry, and compare all saved output and evidence. Do not
    infer bindings from worksheet names or silently recapture in DOM mode.
    """
    from coretax_json import adapt_corporate_detail, has_audit_dump_tables
    from itertools import zip_longest

    registry = audit.get('corporate_registry')
    if (not isinstance(registry, dict) or set(registry) != {'version', 'forms', 'manifest_sha256'}
            or type(registry['version']) is not int or registry['version'] != 1
            or not isinstance(registry['forms'], list)
            or not isinstance(audit.get('capture'), dict)
            or audit['capture'].get('complete') is not True
            or not isinstance(registry['manifest_sha256'], str)
            or registry['manifest_sha256'] != audit['capture'].get('manifest_sha256')
            or audit.get('projection') != {'complete': True}):
        raise JsonSafetyError('Corporate checkpoint lacks current reviewed binding evidence; use a new output folder')
    forms = registry['forms']
    # Keep the fresh inventory identity, never trust the checkpoint to
    # substitute taxpayer/record source fields.
    replay_record = {**record, 'detail_url': saved.get('detail_url')}
    decoded = adapt_corporate_detail(iter(packets), record=replay_record, scope=scope,
                                     observed_forms=forms)
    if (not _corporate_registry_complete(forms=forms, decoded=decoded)
            or has_audit_dump_tables(decoded['sections'], provenance=decoded['provenance'])
            or not _corporate_contract_complete(forms=forms, decoded=decoded)
            or not _reviewed_corporate_field_contracts_complete(forms=forms, decoded=decoded)):
        raise JsonSafetyError('Corporate checkpoint no longer satisfies reviewed completeness; use a new output folder')

    # Compare exact JSON types without materializing another giant serialized
    # copy of the ledger. Tuple/list representation in memory is normalized
    # by the same JSON encoder used for a checkpoint.
    encoder = json.JSONEncoder(sort_keys=True, ensure_ascii=True, separators=(',', ':'), allow_nan=False)
    for original, held in ((decoded['sections'], saved.get('sections')),
                           (decoded['coverage'], audit.get('coverage')),
                           (decoded['provenance'], audit.get('json'))):
        if not all(left == right for left, right in zip_longest(
                encoder.iterencode(original), encoder.iterencode(held))):
            raise JsonSafetyError('Corporate checkpoint projection differs from held source; use a new output folder')


def read_detail_checkpoint(path, record, scope, *, detail_source='dom'):
    """Return only reusable detail fields bound to this inventory record/scope.

    Validate source descriptors and hold original JSON/PDF evidence before reuse;
    never let saved metadata replace inventory identity. Unsafe or changed custody
    raises rather than authorizing a DOM fallback or a COMPLETE checkpoint."""
    validate_detail_source(detail_source)
    path = Path(path).absolute()
    from coretax_pdf import _directories
    from spt_desktop.output_windows import DirectoryGuard, locked_file
    with DirectoryGuard() as guard:
        guard.include(_directories(path.parent))
        with locked_file(path) as stream:
            saved = json.load(stream)
    identity_fields = ('key', 'record_id', 'meta', 'list_url', 'list_page', 'list_page_size',
                       'row_position', 'source_status')
    if (not isinstance(saved, dict) or saved.get('scope') != scope
            or any(saved.get(field) != record.get(field) for field in identity_fields)):
        raise RuntimeError('Existing detail checkpoint belongs to a different record, scope or source; use a new output folder')
    if saved.get('capture_complete'):
        try:
            verify_detail_url(saved.get('detail_url'), list_taxpayer_id(record['list_url']), record['record_id'])
        except RuntimeError as exc:
            raise RuntimeError('Existing detail checkpoint has unverifiable return provenance') from exc
    audit = saved.get('detail_source')
    if detail_source == 'json-only' and audit is None and (
            saved.get('capture_complete') or saved.get('sections') or saved.get('attachments')):
        raise JsonSafetyError('Unaudited DOM checkpoint cannot be reused in strict JSON mode')
    if audit is not None:
        if (not isinstance(audit, dict) or type(audit.get('version')) is not int or audit['version'] != 1
                or audit.get('requested') not in ('dom', 'json-first', 'json-only')
                or audit.get('used') not in ('dom', 'json', 'none')):
            raise JsonSafetyError('Checkpoint detail-source descriptor is unsupported')
        if (audit['requested'] == 'json-only') != (detail_source == 'json-only'):
            raise JsonSafetyError('Checkpoint strict JSON mode does not match the requested mode')
        if detail_source == 'json-only' and audit['used'] == 'dom':
            raise JsonSafetyError('DOM checkpoint cannot be reused in strict JSON mode')
        if audit['used'] == 'none' and (audit['requested'] not in ('json-only', 'json-first')
                or saved.get('capture_complete') or saved.get('sections') or saved.get('attachments')):
            raise JsonSafetyError('Incomplete JSON checkpoint cannot contain completed detail')
        if audit['used'] == 'json' and (audit['requested'] not in ('json-first', 'json-only')
                or detail_source != audit['requested']):
            raise JsonSafetyError('Checkpoint JSON source does not match the requested mode')
        if audit.get('capture') is not None or audit['used'] == 'json':
            from coretax_json_capture import checkpoint_bodies
            if audit['used'] == 'json' and record['meta'].get('Jenis Pajak') == 'PPh Badan':
                from coretax_build_pins import historical_corporate_replay
                # Full custody and current projection checks remain mandatory.
                with historical_corporate_replay(audit.get('capture')):
                    packets = checkpoint_bodies(path.parent.parent, audit.get('capture'), saved, scope)
                    _revalidate_corporate_checkpoint(saved, record, scope, audit, packets)
            else:
                packets = checkpoint_bodies(path.parent.parent, audit.get('capture'), saved, scope)
                if (saved.get('capture_complete') is True and audit['used'] == 'dom'
                        and record['meta'].get('Jenis Pajak') == 'PPh Badan'):
                    totals = {}
                    _check_corporate_request_identities([p['context'] for p in packets], record, scope)
                    for _ in _track_l9_original_totals(packets, record, scope, saved.get('detail_url'), totals):
                        pass
                    _reconcile_l9_dom(saved, totals)
                    if saved.get('capture_complete') is not True:
                        raise JsonSafetyError('Corporate DOM checkpoint contradicts verified L9 totals; use a new output folder')
        if audit['used'] == 'json':
            from coretax_pdf import pdf_custody
            probe = {'npwp': scope[0], 'year': scope[1], 'year_basis': scope[2],
                     'complete': False, 'records': [saved]}
            probe['output_attachments'] = [{**item, 'record_id': saved['record_id'], 'scope': list(scope)}
                for item in saved.get('attachments', []) if item['status'] == 'COMPLETE']
            try:
                with pdf_custody(probe, path.parent.parent):
                    pass
            except (OSError, ValueError):
                # A missing or changed PDF invalidates the checkpoint; do not
                # expose private paths or turn this into a DOM fallback.
                raise JsonSafetyError('Checkpoint PDF custody cannot be safely verified') from None
    # Berkas detail tidak boleh menimpa identitas atau metadata asal inventaris.
    return {field: saved[field] for field in ('detail_url', 'sections', 'capture_complete', 'scope', 'attachments', 'detail_source') if field in saved}


def _benchmark_tax_kind(record):
    value = record.get('meta', {}).get('Jenis Pajak')
    if type(value) is not str:
        return 'other'
    return {'PPN': 'ppn', 'PPh Pasal 21/26': 'pph21', 'PPh Unifikasi': 'unifikasi',
            'PPh Badan': 'corporate'}.get(value, 'other')


def _benchmark_result(record):
    try:
        result = {'status': 'COMPLETE' if record.get('capture_complete') is True else 'PARTIAL'}
        sections = record.get('sections')
        if type(sections) is not list:
            return result
        tables = [table for section in sections for table in section.get('tables', [])]
        result.update(forms=len(sections), grids=len(tables))
        # Unknown counts are absent, not fabricated zeroes. Footer/layout rows
        # must not be inferred to be business rows when no body count is supplied.
        for output, key in (('body_rows', 'body_row_count'), ('pages', 'pages')):
            if all(type(t.get(key)) is int and t[key] >= 0 for t in tables):
                result[output] = sum(t[key] for t in tables)
        return result
    except Exception:
        # Optional diagnostics must never replace capture/Stop outcomes.
        return {}


def _verify_restored_metadata(page, run, record, current_meta, api_record, folder, ordinal, check_cancel):
    """Prove a display alias before View without changing inventory literals."""
    failure = 'SPT metadata changed since inventory; refusing to capture a different return'
    for field in ('Jenis Pajak', 'Model SPT', 'Nomor Bukti Penerimaan'):
        _check_cancel(check_cancel)
        if record['meta'].get(field, '') != current_meta.get(field, ''):
            raise RuntimeError(failure)
    left, right = record['meta'].get('Masa Pajak', ''), current_meta.get('Masa Pajak', '')
    if left == right:
        return
    saved_proof = record.get('period_equivalence')
    occurrences = record.get('source_occurrences')
    source_keys = ('key', 'source_status', 'list_url', 'list_page', 'row_position')
    fresh = ('period_equivalence' not in record and record.get('source_status') == 'SPT Dilaporkan'
             and isinstance(occurrences, list) and len(occurrences) == 1
             and isinstance(occurrences[0], dict)
             and occurrences[0].get('meta') == record['meta']
             and all(key in record and occurrences[0].get(key) == record[key] for key in source_keys))
    if not fresh and not isinstance(saved_proof, dict):
        raise RuntimeError(failure)
    _check_cancel(check_cancel)
    diagnostics.record('catalog.checkpoint', catalog_stage='restoration')
    proof = None
    try:
        catalog = read_period_catalog(page)
        _check_cancel(check_cancel)
        proof = prove_period_equivalence(left, right, catalog, run['year'])
    except Exception:
        diagnostics.record('catalog.validation', catalog_reason='evaluation_error')
    _check_cancel(check_cancel)
    if proof is None or api_record.get('TaxPeriodCode') != proof['code']:
        raise RuntimeError(failure)
    if not fresh:
        if any(proof[key] != saved_proof.get(key) for key in ('code', 'label', 'catalog_binding_sha256')):
            raise RuntimeError(failure)
        return
    # Exclusive private evidence: never replace inventory or an earlier snapshot.
    _check_cancel(check_cancel)
    name = f'period-catalog-restoration-{ordinal:04d}-{uuid4().hex}.json'
    with (folder / name).open('x', encoding='utf-8') as handle:
        json.dump(catalog, handle, ensure_ascii=False, indent=2)
    _check_cancel(check_cancel)
    record['period_equivalence'] = {**proof, 'catalog_file': name}


_RESTORED_RECEIPTS_JS = r"""owner => {
 const visible=e=>e.isConnected && !!e.getClientRects().length &&
     !['hidden','collapse'].includes(getComputedStyle(e).visibility);
 const tables=[...document.querySelectorAll('.main-content table')].filter(visible);
 if(tables.length!==1 || !visible(owner))return null;
 const t=tables[0];
 if((t.closest('p-table')||t.parentElement)!==owner)return null;
 const headers=[...(t.tHead?.rows[0]?.cells??[])];
 if(headers.some(cell=>cell.colSpan!==1 || cell.rowSpan!==1))return null;
 const value=cell=>{
   const copy=cell.cloneNode(true);
   copy.querySelectorAll('.p-column-title,button,input,svg,script,style').forEach(e=>e.remove());
   return (copy.textContent??'').replace(/\s+/g,' ').trim();
 };
 const columns=headers.flatMap((cell,i)=>value(cell)==='Nomor Bukti Penerimaan'?[i]:[]);
 if(columns.length!==1)return null;
 const rows=[...t.tBodies].flatMap(body=>[...body.rows]).filter(
     row=>visible(row)&&!row.classList.contains('p-datatable-emptymessage'));
 if(rows.length>500)return null;
 return rows.map(row=>row.cells.length===headers.length&&
     [...row.cells].every(cell=>cell.colSpan===1&&cell.rowSpan===1)?
     value(row.cells[columns[0]]):null);
}"""


def _first_page_receipts_match(container, observer, response, taxpayer_id, check_cancel):
    """Prove rendered row identity without trusting stale paginator controls."""
    rows = response['rows']
    if (response['first'] != 0 or not 0 < len(rows) <= 500
            or len(rows) != min(response['total'], response['page_size'])):
        return False

    def still_current():
        # wait() returns a shallow copy of the latest owned response.
        latest = observer.latest
        return (latest is not None and latest.get('sequence') == response['sequence']
                and latest.get('rows') is rows)

    _check_cancel(check_cancel)
    validate_inventory_rows(rows, taxpayer_id)
    api = [row.get('BpsNo') for row in response['rows']]
    if any(not isinstance(value, str) or not value.strip() for value in api):
        return False
    api = [' '.join(value.split()) for value in api]
    if len(set(api)) != len(api):
        return False
    observer._check_state()
    if not still_current():
        return False
    try:
        dom = container.evaluate(_RESTORED_RECEIPTS_JS)
    except PlaywrightError:
        _check_cancel(check_cancel)
        observer._check_state()
        return False
    _check_cancel(check_cancel)
    observer._check_state()
    return still_current() and dom == api


def _restore_inventory_page(page, observer, record, taxpayer_id, max_pages, check_cancel, *, history=None):
    """Restore only the inventoried page through the owned list observer.

    Caller installs the original filter route. Keep inspected paginator actions,
    module-owned hooks, offsets and Stop checks in their original order; return
    the original bound response, never a reconstructed listing.
    """
    current_response = _restore_list_response(
        page, observer, record['list_url'], taxpayer_id, check_cancel, history=history)
    table = page.locator('.main-content table').first
    container = table.element_handle().evaluate_handle('e=>e.closest(\"p-table\")||e.parentElement')
    try:
        current_size = container.query_selector('.p-paginator-rpp-options .p-dropdown-label')
        desired = record.get('list_page_size')
        if desired and current_size and current_size.inner_text().strip() != str(desired):
            before = observer.sequence
            with diagnostics.measure('list_restore_page_size'):
                if maximize_page_size(page, container, check_cancel=check_cancel):
                    current_response = observer.wait(before)
            if current_size.inner_text().strip() != str(desired):
                raise RuntimeError('Could not restore inventory page size; row provenance would be ambiguous')
        size = current_response['page_size']
        if desired and size != desired:
            raise RuntimeError('Restored list response has an unexpected page size')
        target = (record['list_page'] - 1) * size
        # Restore relative to the freshly verified response instead of always
        # navigating back to page one and replaying pages already reached.
        for _ in range(max_pages):
            _check_cancel(check_cancel)
            if current_response['first'] == target:
                break
            forward = current_response['first'] < target
            direction = 'next' if forward else 'prev'
            button = _list_paginator(container, f'.p-paginator-{direction}:not([disabled]):not(.p-disabled)')
            if not button:
                raise RuntimeError('Inventory page is no longer available; source changed')
            expected = current_response['first'] + (size if forward else -size)
            before = observer.sequence
            try:
                with diagnostics.measure('list_restore_pagination'):
                    observer._check_state()
                    button.evaluate('(e)=>e.click()')
                    current_response = observer.wait(before)
            finally:
                button.dispose()
            if current_response['first'] != expected or current_response['page_size'] != size:
                raise RuntimeError('Restored list response has an unexpected page offset or size')
        if current_response['first'] != target:
            raise RuntimeError(f'List restore page limit {max_pages} reached')
        if target == 0:
            previous = _list_paginator(container, '.p-paginator-prev:not([disabled]):not(.p-disabled)')
            if previous is not None:
                previous.dispose()
                if (record.get('source_status') != 'SPT Dilaporkan'
                        or not _first_page_receipts_match(
                            container, observer, current_response, taxpayer_id, check_cancel)):
                    raise RuntimeError('Enabled Previous contradicts verified first page')
        return current_response
    finally:
        container.dispose()


def _close_detail_resources(observer, group_routes, *, active_error):
    """Attempt every owned teardown without masking the collector outcome.

    Security refusals remain fatal even if raised by cleanup. Otherwise an
    active capture error (including Stop) owns the outcome; a cleanup error
    on a successful body must itself fail the collection.
    """
    failure = active_error
    security = (PortalAccessBlocked, JsonSafetyError)
    callbacks = [group_routes.close]
    if observer is not None:
        observer.request_filter = None
        callbacks.insert(0, observer.close)
    for close in callbacks:
        try:
            close()
        except (Exception, KeyboardInterrupt) as error:
            # Contain ordinary teardown failures and explicit Stop only.
            # Process-exit and generator termination are not intercepted.
            # Preserve sanitized secondary diagnostics and attempt the other
            # resource for the supported browser/interrupt failure classes.
            diagnostics.record('operation.failed', level='WARNING', phase='details', error=error)
            if (failure is None
                    or isinstance(error, security) and not isinstance(failure, security)
                    or active_error is None and isinstance(error, KeyboardInterrupt)
                    and isinstance(failure, Exception) and not isinstance(failure, security)):
                failure = error
    if failure is not None and failure is not active_error:
        raise failure


def _reuse_detail_checkpoint(checkpoint, record, scope, detail_source, run, ordinal,
                             on_progress, timing):
    if not checkpoint.exists():
        return False
    saved = read_detail_checkpoint(checkpoint, record, scope, detail_source=detail_source)
    # COMPLETE lama belum membuktikan inspeksi lampiran Badan.
    # Hanya resume live yang mengambil ulang; ekspor offline tetap kompatibel.
    needs_financial = record['meta'].get('Jenis Pajak') == 'PPh Badan'
    if not (saved.get('capture_complete') and (not needs_financial or saved.get('attachments'))):
        return False
    diagnostics.record('checkpoint.reused', phase='details')
    record.update(saved)
    timing.update(cached=True, source_used=saved.get('detail_source', {}).get('used', 'dom'))
    diagnostics.record('detail.source', source_used=timing['source_used'],
                       source_reason='checkpoint_reuse')
    print(f"Resume {ordinal}/{len(run['records'])}: verified checkpoint", flush=True)
    if on_progress:
        on_progress(run, ordinal)
    return True


def _restore_detail_group(page, observer, record, active_group, current_response,
                          group_routes, history, max_pages, check_cancel):
    taxpayer_id = list_taxpayer_id(record['list_url'])
    condition = record.get('list_filter')
    # Pemulihan daftar harus memakai halaman, ukuran, dan filter asal;
    # RecordId tetap dicocokkan sebelum View meski posisi baris berubah.
    group = (record['list_url'], record['list_page'], record.get('list_page_size'),
             json.dumps(condition, sort_keys=True, ensure_ascii=False))
    if group != active_group:
        with diagnostics.measure('list_restore'):
            observer.request_filter = None
            group_routes.close()
            if condition is not None:
                observer.request_filter = group_routes.enter_context(
                    InventoryFilterRoute(page, taxpayer_id, condition, check_cancel=check_cancel))
            current_response = _restore_inventory_page(
                page, observer, record, taxpayer_id, max_pages, check_cancel,
                history=history if history['group'] == group else None)
            history['detail_url'] = None
            history['group'] = None
            active_group = group
    observer._check_state()
    if condition is not None:
        validate_partition_response(current_response, condition)
        if current_response['binding']['request']['Rows'] != record.get('list_page_size'):
            raise JsonSafetyError('Filtered inventory page size changed during restoration')
    return taxpayer_id, group, active_group, current_response


def _save_listing_identity(record, current_response, scope, folder, ordinal, detail_source):
    if (detail_source not in ('json-first', 'json-only')
            or record['meta'].get('Jenis Pajak') not in ('PPN', 'PPh Pasal 21/26', 'PPh Unifikasi', 'PPh Badan')):
        return
    from coretax_masa_json import (bind_ppn_listing_identity, bind_pph21_listing_identity,
                                   bind_unifikasi_listing_identity, bind_corporate_listing_identity)
    prefix, bind_identity = {
        'PPN': ('ppn', bind_ppn_listing_identity),
        'PPh Pasal 21/26': ('pph21', bind_pph21_listing_identity),
        'PPh Unifikasi': ('unifikasi', bind_unifikasi_listing_identity),
        'PPh Badan': ('corporate', bind_corporate_listing_identity),
    }[record['meta']['Jenis Pajak']]
    identity = bind_identity(current_response, record=record, scope=scope)
    if not identity['eligible']:
        return
    from coretax_pdf import _directories
    from spt_desktop.output_windows import DirectoryGuard
    relative = Path('listing-responses') / f'{prefix}-identity-{ordinal:04d}-{uuid4().hex}.json'
    target = (folder / relative).absolute()
    with DirectoryGuard() as guard:
        # Detail-only/resumed collection need not have saved inventory bodies.
        guard.include(_directories(target.parent.parent))
        target.parent.mkdir(exist_ok=True)
        guard.include(_directories(target.parent))
        with target.open('xb') as handle:
            handle.write(current_response['body'])
            handle.flush()
            os.fsync(handle.fileno())
    record['source_fields'] = identity['source_fields']
    record['source_identity'] = {**identity['source_identity'],
                                 'relative_path': relative.as_posix()}


@diagnostics.traced('details')
def collect_details(page, run, folder, max_pages=1000, detail_limit=None, on_progress=None,
                    check_cancel=None, *, detail_source='dom',
                    l3b_api_first=False, masa_api_first=False,
                    on_attachment_progress=None):
    """Resume verified checkpoints and capture the selected inventoried returns.

    Mutate run and its private checkpoints in inventory order, retaining literal
    record/scope/source identity. Inspect only read-only View actions after fresh
    list binding. Stop and fatal JSON safety refusals propagate; ordinary driver
    failures retain fixed public error categories and PARTIAL. Final completion
    requires persisted detail reconciliation, independently of later publication."""
    validate_detail_source(detail_source)
    if detail_source == 'json-only' and any(
            r.get('meta', {}).get('Jenis Pajak') != 'PPh Badan' for r in run['records']):
        raise ValueError('json-only detail capture supports PPh Badan only')
    _check_cancel(check_cancel)
    folder = Path(folder)
    checkpoint_dir = folder / 'returns'
    checkpoint_dir.mkdir(parents=True, exist_ok=True)
    observer = None
    active_group, current_response = None, None
    # Keep owned goto as the default until a controlled live comparison.
    history = {'enabled': os.environ.get('SPT_LIST_RESTORE_HISTORY') == '1',
               'detail_url': None, 'group': None}
    group_routes = ExitStack()
    run['errors'] = [e for e in run.get('errors', []) if e.get('phase') != 'details']
    scope = [run['npwp'], run['year'], run['year_basis']]
    run['complete'] = False
    attempted = 0
    body_completed = False
    try:
        observer = ListObserver(page, check_cancel=check_cancel)
        for ordinal, record in enumerate(run['records'], 1):
            with diagnostics.detail_context(ordinal=ordinal, tax_kind=_benchmark_tax_kind(record), source_requested=detail_source):
                with diagnostics.measure('return_detail', source_used='none', cached=False) as timing:
                    try:
                        _check_cancel(check_cancel)
                        checkpoint = checkpoint_dir / f'{ordinal:04d}.json'
                        if _reuse_detail_checkpoint(checkpoint, record, scope, detail_source,
                                                    run, ordinal, on_progress, timing):
                            continue
                        if detail_limit is not None and attempted >= detail_limit:
                            run['errors'].append({'object': 'Scope', 'phase': 'details', 'message': f'Test detail limit {detail_limit} reached; full export not complete'})
                            break
                        attempted += 1
                        record['scope'] = [run['npwp'], run['year'], run['year_basis']]
                        print(f"Detail {ordinal}/{len(run['records'])}: {record['meta'].get('Jenis Pajak', '')} | {record['meta'].get('Masa Pajak', '')}", flush=True)
                        detail, is_popup, json_capture = None, False, None
                        portal_blocked = False
                        # Explicit sentinel: only this record's own unwinding
                        # counts. sys.exception() alone would also see an
                        # unrelated exception the caller is handling.
                        unwinding = None
                        try:
                            # Outer sentinel: anything escaping the capture
                            # body or its inner handlers (including a Stop or
                            # Ctrl+C raised by the recovery probe) is this
                            # record's own unwinding. An unrelated exception
                            # the caller is handling never passes here.
                            try:
                                taxpayer_id, group, active_group, current_response = _restore_detail_group(
                                    page, observer, record, active_group, current_response,
                                    group_routes, history, max_pages, check_cancel)
                                identifiers = validate_inventory_rows(current_response['rows'], taxpayer_id)
                                if record['record_id'] not in identifiers:
                                    raise RuntimeError('Inventoried SPT is not on the expected source page; rerun inventory')
                                position = identifiers.index(record['record_id'])
                                table = page.locator('.main-content table').first
                                source_row = table.locator('tbody tr').nth(position)
                                data = table.evaluate(TABLE_JS)
                                current_meta = dict(zip(data['headers'], data['rows'][position]))
                                _verify_restored_metadata(page, run, record, current_meta,
                                    current_response['rows'][position], folder, ordinal, check_cancel)
                                observer._check_state()
                                _save_listing_identity(record, current_response, scope, folder,
                                                       ordinal, detail_source)
                                session = nullcontext(None)
                                if detail_source in ('json-first', 'json-only'):
                                    from coretax_json_capture import DetailJsonCapture
                                    api_options = {}
                                    if detail_source == 'json-first':
                                        if l3b_api_first:
                                            api_options['l3b_api_first'] = True
                                        if masa_api_first:
                                            api_options['masa_api_first'] = masa_api_first
                                        api_options['on_attachment_progress'] = on_attachment_progress
                                    session = DetailJsonCapture(page.context, page, record, scope, folder,
                                                                ordinal=ordinal, check_cancel=check_cancel, **api_options)
                                with session as json_capture:
                                    with diagnostics.measure('open_detail'):
                                        detail, is_popup, verified_route = open_return_readonly(
                                            page, source_row, taxpayer_id, record['record_id'],
                                            json_capture=json_capture,
                                            verify_source=observer._check_state)
                                        detail.set_viewport_size({'width': 1600, 'height': 1000})
                                    # The route verified by open_return_readonly is
                                    # the baseline for the whole detail traversal; a
                                    # later viewport resize or SPA switch cannot
                                    # replace it with a live read.
                                    if json_capture is None:
                                        timing['source_used'] = 'dom'
                                        diagnostics.record('detail.source', source_used='dom', source_reason='dom_requested')
                                        capture = capture_detail(detail, max_pages=max_pages, check_cancel=check_cancel,
                                                                 record=record, folder=folder,
                                                                 expected_route=verified_route)
                                    else:
                                        capture = _hybrid_detail(detail, record, scope, folder, json_capture, max_pages,
                                                                 check_cancel, detail_source=detail_source,
                                                                 verified_route=verified_route)
                                timing['source_used'] = capture.get('detail_source', {}).get('used', 'dom')
                                if 'detail_source' in capture:
                                    record['detail_source'] = capture['detail_source']
                                # Refused records carry the held attempt URL in
                                # the capture result; never overwrite it with
                                # the live (possibly navigated) page URL.
                                record.update({'detail_url': capture.get('detail_url') or detail.url, 'sections': capture['sections'], 'capture_complete': capture['capture_complete'], 'scope': [run['npwp'], run['year'], run['year_basis']]})
                                record['attachments'] = capture.get('attachments', [])
                                for error in capture['errors']:
                                    _check_cancel(check_cancel)
                                    run['errors'].append({'object': record['record_id'] + '/' + error['object'], 'phase': 'details', 'message': error['message']})
                            except CaptureCancelled as exc:
                                portal_blocked = isinstance(exc, PortalAccessBlocked)
                                unwinding = exc
                                record.update(capture_complete=False, sections=[], attachments=[])
                                record.pop('detail_source', None)
                                raise
                            except Exception as exc:
                                diagnostics.record('capture.partial', level='WARNING', error=exc)
                                active_group = None
                                record['capture_complete'] = False
                                if isinstance(exc, JsonSafetyError) and json_capture is not None:
                                    unwinding = exc
                                    record.update(sections=[], attachments=[])
                                    record.pop('detail_source', None)
                                    raise
                                try:
                                    _refuse_confirmed_portal_block(
                                        detail if detail is not None else page, check_cancel,
                                        stage='details', point='detail_failure')
                                except PortalAccessBlocked as blocked:
                                    portal_blocked = True
                                    unwinding = blocked
                                    record.update(sections=[], attachments=[])
                                    record.pop('detail_source', None)
                                    raise
                                # The external driver may include tokens, URLs or tax
                                # payloads in its message; retain only a fixed category.
                                message = _capture_failure_message(exc)
                                run['errors'].append({'object': record['record_id'], 'phase': 'details', 'message': message})
                                print(f'Detail partial: {message}', flush=True)
                        except BaseException as exc:
                            # Anything escaping the capture body or its
                            # inner handlers, including Stop/Ctrl+C from
                            # the recovery probe, is this record's own
                            # unwinding; the outer finally owns it.
                            unwinding = exc
                            raise
                        finally:
                            # Only this record's own unwinding counts. The
                            # sentinel excludes an unrelated exception that
                            # the caller happens to be handling.
                            active_error = unwinding
                            if detail is not None and is_popup:
                                detail.close()
                            elif detail is not None:
                                active_group = None
                                if detail is page and record.get('capture_complete') is True:
                                    history['detail_url'] = record.get('detail_url')
                                    history['group'] = group
                            _atomic_checkpoint(checkpoint, record)
                            try:
                                _atomic_checkpoint(folder / 'run.json', run)
                            except coretax_run_json.RunJsonTooLarge as error:
                                # A deterministic size refusal never replaces an
                                # active Stop, portal block, interrupt or fatal
                                # refusal. Prior aggregate bytes stay durable.
                                diagnostics.record('operation.failed', level='ERROR', error=error,
                                                   phase='details', status='ERROR',
                                                   reason='run_json_too_large')
                                if active_error is None:
                                    raise
                            # CLI progress may export every fifth return. A
                            # confirmed refusal or any unwinding failure must
                            # not trigger that export.
                            if on_progress and not portal_blocked and active_error is None:
                                on_progress(run, ordinal)
                    finally:
                        timing.update(_benchmark_result(record))
        body_completed = True
    finally:
        # sys.exception() is the unwinding body exception, if any. Ignore
        # an exception being handled by the caller after normal completion.
        # No catch-all is needed to preserve fatal errors through teardown.
        active_error = None if body_completed else sys.exception()
        _close_detail_resources(observer, group_routes, active_error=active_error)
    # Baca ulang checkpoint tersimpan dan agregasikan sebelum menetapkan COMPLETE.
    for ordinal, record in enumerate(run['records'], 1):
        _check_cancel(check_cancel)
        checkpoint = checkpoint_dir / f'{ordinal:04d}.json'
        if checkpoint.exists():
            record.update(read_detail_checkpoint(checkpoint, record, scope, detail_source=detail_source))
    run['complete'] = bool(run.get('inventory_complete')) and not run['errors'] and all(r.get('capture_complete') for r in run['records'])
    return run
