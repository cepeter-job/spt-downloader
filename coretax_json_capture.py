"""Owned detail observations, not decoded tax records or primary identity proof.

Callbacks retain bounded driver metadata only. A completed response is read once
on the caller's thread, checked, and written immediately. Driver body() and JSON
parsing can still allocate a whole body; budgets are not hard RAM/interrupt caps.

Exception-handling policy for this module:
- Driver probes can fail through Playwright/CDP or an adapter. Preserve the
  bounded unavailable-proof fallback and surrounding Stop checks.
- Never forward exception text into captured JSON or diagnostics.
"""
from contextlib import contextmanager, ExitStack
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import random
import re
import stat
import sys
import time
from time import sleep as _sleep
from urllib.parse import parse_qsl, unquote, urlparse
from uuid import uuid4

from spt_desktop.json_policy import SECRET_KEYS as _SECRET_KEYS, SECRET_TEXT as _SECRET_TEXT
from coretax_json import (BindingLostError, JsonSafetyError, PPH21_REFERENCE_URLS, UNIFIKASI_REFERENCE_URL,
                          CORPORATE_COUNTRY_REFERENCE_URL, CORPORATE_L10A_ACQUISITION_URLS, CORPORATE_TIN_LOOKUP_URL,
                          CORPORATE_L4_REFERENCE_URLS, L10A_CATALOG_MAX_BYTES, L4_CATALOG_MAX_BYTES,
                          CORPORATE_REFERENCE_REQUESTS, CORPORATE_INDUK_REFERENCE_URLS,
                          INDUK_RATE_CATALOG_MAX_BYTES,
                          _current_corporate_reference_sources, ORIGIN,
                          _capture_clock_interval, _capture_component_lifetime, _capture_l8_lifetime,
                          _capture_l7_lifetime, _capture_corporate_reference_providers,
                          _corporate_reference_builds, _capture_l10b_lifetime, _capture_l10c_lifetime,
                          _object_pairs, _reject_constant, _trusted_origin)
from spt_desktop import diagnostics
from spt_desktop.output_windows import DirectoryGuard, locked_file

MAX_RESPONSES = 1024
MAX_BODY_BYTES = 32 * 1024 * 1024
# Fixed reasons reported by the L7 child-history script; enum-only diagnostics.
_L7_JS_REASONS = frozenset({'budget', 'chain', 'enabled', 'roles', 'shape', 'document',
                            'removed', 'depth', 'unknown', 'visibility', 'identity',
                            'boundary', 'initial', 'detached'} | {
    kind + '_' + str(index)
    for kind in ('chain_owner', 'chain_form')
    for index in range(1, 5)} | {
    'chain_prefix_' + family + '_' + str(index)
    for family in ('ui', 'p', 'rsh', 'rshshr', 'other')
    for index in range(1, 5)})
MAX_TOTAL_BYTES = 128 * 1024 * 1024
DRAIN_SECONDS = 20
L4_CATALOG_TIMEOUT_MS = 8000
L10A_CATALOG_TIMEOUT_MS = 8000
MAX_REQUEST_METADATA_BYTES = 65536
_L10A_CATALOG_EVIDENCE_URLS = {*CORPORATE_L10A_ACQUISITION_URLS, CORPORATE_COUNTRY_REFERENCE_URL}
_BROWSER_CLOCK = '() => ({epoch_ms:Date.now(),timezone:Intl.DateTimeFormat().resolvedOptions().timeZone})'
_L10C_FINAL_SAMPLE = '''(h) => {
 // corporate-l10c-final-clock: the same last RPC owns child and end clock.
 const state=h.sample();
 return {state,clock:{epoch_ms:Date.now(),timezone:Intl.DateTimeFormat().resolvedOptions().timeZone}};
}'''
_COMPONENT_OWNERS = """() => {
 const visible=e=>{for(let p=e;p;p=p.parentElement){const s=getComputedStyle(p);
   if(p.hidden||s.display==='none'||s.visibility==='hidden'||s.visibility==='collapse')return false;}
   return !!e.getClientRects().length;};
 const count=s=>Array.from(document.querySelectorAll(s)).filter(visible).length;
 return {source_owner:count('rshshr-submitted-returnsheets')===1,
         detail_owner:count('rshshr-corporate-income-tax-return')===1};
}"""
_FINAL_LIFETIMES = """(d, histories) => {
 // corporate-final-lifetimes: one synchronous turn, not successive RPCs.
 // Only these already-owned history handles can supply child facts. Each
 // sample drains its MutationObserver; an unavailable sibling cannot hide a
 // changed one. No async work, DOM writes or business-value reads occur here.
 const read=h=>{if(!h)return null;try{return h.sample();}catch{return null;}};
 const l8=read(histories.l8),l7=read(histories.l7),l10b=read(histories.l10b),l10c=read(histories.l10c);
 let owners=null;
 try{owners=(""" + _COMPONENT_OWNERS + """)();}catch{}
 // The final clock belongs to this same turn: a later clock RPC could pump a
 // sibling replacement after its sample.
 return {same_document:d===document,owners,l8,l7,l10b,l10c,
   clock:{epoch_ms:Date.now(),timezone:Intl.DateTimeFormat().resolvedOptions().timeZone}};
}"""
_L7_HISTORY = """(d) => {
 // corporate-l7-history: independent of the L8 all-DOM budget.
 const selectors=['rshshr-corporate-income-tax-return','rshshr-citr-l7-form',
                  'rsh-citr-l7-grid1','p-table','table'];
 const hosts=selectors.slice(0,3).join(','), candidates=selectors.join(',');
 const state={available:d===document&&!d.querySelector(hosts),changed:false,complete:false};
 let roles=[null,null,null,null,null],ancestors=new Set(),remaining=4096;
 let tab=null,panel=null,started=false,ended=false;
 // Fixed reason for the first refusal; value-free and never a DOM fact.
 let reason='ok';
 const note=name=>{if(reason==='ok')reason=name;};
 reason=d!==document?'document':(state.available?'ok':'initial');
 const observer=new MutationObserver(records=>process(records));
 const unavailable=()=>{note('unknown');state.available=false;observer.disconnect();};
 const debit=()=>{if(--remaining<0){note('budget');unavailable();return false;}return true;};
 const remember=node=>{
   let depth=0;
   for(let p=node.parentElement;p;p=p.parentElement){
     ancestors.add(p);
     if(++depth>64||ancestors.size>64){note('depth');unavailable();return;}
   }
 };
 const adopt=(node,index,removed)=>{
   if(!debit())return;
   if(removed){state.changed=true;return;}
   if(roles[index]&&roles[index]!==node){state.changed=true;return;}
   if(!roles[index]){roles[index]=node;remember(node);}
   if(!node.isConnected||node.ownerDocument!==d)state.changed=true;
 };
 const inside=target=>roles[1]&&(target===roles[1]||roles[1].contains(target));
 const inspect=(node,target,removed)=>{
   if(node.nodeType!==1)return false;
   // Exact structural queries, never traversal of business row/text nodes.
   // Query-engine/MutationObserver allocations are not claimed as a hard cap.
   const found=node.querySelectorAll(candidates);
   let relevant=false;
   const visit=element=>{
     const index=selectors.findIndex(selector=>element.matches(selector));
     if(index<3){relevant=true;adopt(element,index,removed);return;}
     const scope=inside(element)||inside(target)||roles.includes(element);
     if(scope){relevant=true;adopt(element,index,removed);}
     else if(!target.isConnected&&(roles.includes(target)||ancestors.has(target))){
       // Only a retained role or a remembered chain ancestor is provable L7
       // attribution; a detached contains() check cannot prove ownership, so
       // unrelated document teardown is not L7 evidence.
       relevant=true;note('detached');if(debit())unavailable();
     }
   };
   if(node.matches(candidates))visit(node);
   for(const element of found){if(remaining<0)break;visit(element);}
   return relevant;
 };
 const process=records=>{
   if(!state.available)return;
   for(const record of records){
     let relevant=false,removedStructure=false;
     const local=inside(record.target);
     const body=local&&record.target.nodeType===1&&
       !!record.target.closest('thead,tbody,tfoot');
     for(const node of record.removedNodes){
       if(node.nodeType!==1)continue;
       if(roles.some(role=>role&&(node===role||node.contains(role)))||ancestors.has(node)){
         state.changed=true;relevant=true;
       }
       if(inspect(node,record.target,true))relevant=true;
       // Removed ordinary wrappers can lose their children before delivery.
       // Their continuity cannot be reconstructed from final selectors alone.
       if(local&&!body)removedStructure=true;
       if(remaining<0)break;
     }
     for(const node of record.addedNodes){
       if(remaining<0)break;
       if(inspect(node,record.target,false))relevant=true;
     }
     if(local&&!body)relevant=true;
     if(relevant&&!debit())break;
     if(removedStructure&&!state.changed){note('removed');unavailable();}
     if(remaining<0)break;
   }
 };
 const snapshot=()=>{
   if(d!==document){note('document');state.changed=true;return false;}
   if(!state.available)return false;
   if(roles.some(role=>!role)){note('roles');return false;}
   if(roles.some(role=>!role.isConnected||role.ownerDocument!==d)){
     state.changed=true;return false;
   }
   const unique=selectors.slice(0,3).every((selector,index)=>{
     const nodes=d.querySelectorAll(selector);return nodes.length===1&&nodes[0]===roles[index];
   })&&roles[1].querySelectorAll('p-table').length===1&&roles[1].querySelectorAll('table').length===1;
   if(!unique){note('shape');state.changed=true;return false;}
   // Known framework outlets may be transparent; another business component
   // cannot lend its children to the declared corporate owner chain.
   const transparent=new Set(['p-tabview','p-tabpanel','ui-grid-offline']);
   const corporateHost=/^rsh(shr)?-(citr|corporate)-/;
   // Framework outlets (PrimeNG p-*, ui-*) and the corporate component family
   // are hosts; another *-form or an unknown business tag is not.
   const frameworkHost=/^(p|ui)-/;
   const family=name=>name.startsWith('rshshr-')?'rshshr':name.startsWith('rsh-')?'rsh':
     name.startsWith('ui-')?'ui':name.startsWith('p-')?'p':'other';
   const chain=roles.slice(1).every((role,index)=>{
     if(role.closest(selectors[index])!==roles[index]){note('chain_owner_'+(index+1));return false;}
     for(let p=role.parentElement;p&&p!==roles[index];p=p.parentElement){
       if(p.localName.includes('-')&&!transparent.has(p.localName)){
         if(!p.localName.endsWith('-form')&&
            (corporateHost.test(p.localName)||frameworkHost.test(p.localName)))continue;
         note(p.localName.endsWith('-form')?'chain_form_'+(index+1)
              :'chain_prefix_'+family(p.localName)+'_'+(index+1));
         return false;
       }
     }
     return true;
   });
   // Unknown initial ancestry is unsupported, not an invented ownership fact.
   if(!chain){note('chain');if(started)state.changed=true;else unavailable();return false;}
   return true;
 };
 const enabled=visible=>{
   if(!tab||!panel||!tab.isConnected||!panel.isConnected||tab.ownerDocument!==d||panel.ownerDocument!==d)return false;
   const form=roles[1],li=tab.closest('li'),view=form.closest('.p-tabview');
   const id=tab.getAttribute('aria-controls'),href=tab.getAttribute('href');
   if(!li||!view||form.closest('.p-tabview-panel')!==panel||tab.closest('.p-tabview')!==view||
      !roles[0].contains(view)||!panel.matches('.p-tabview-panel')||!id||panel.id!==id||
      [...view.querySelectorAll('[id]')].filter(e=>e.id===id).length!==1||
      tab.textContent.trim()!=='L7'||li.classList.contains('p-disabled')||
      tab.getAttribute('aria-disabled')==='true'||!(href===null||href===''||href==='#'||href==='#'+id))return false;
   if(!visible)return true;
   for(let p=form;p;p=p.parentElement){const style=getComputedStyle(p);
     if(p.hidden||style.display==='none'||style.visibility==='hidden'||style.visibility==='collapse')return false;}
   return !!form.getClientRects().length&&!!tab.getClientRects().length;
 };
 observer.observe(d,{childList:true,subtree:true});
 const sample=()=>{
   process(observer.takeRecords());
   const valid=snapshot();
   if(started&&valid&&!enabled(false)){note('visibility');state.changed=true;}
   state.complete=!!(state.available&&!state.changed&&valid&&started&&ended);
   return {...state};
 };
 return {sample,why:()=>reason,bind:args=>{
   process(observer.takeRecords());
   if(!snapshot())return {...state};
   if(args.form!==roles[1]||args.grid!==roles[2]||args.table!==roles[4]){note('identity');state.changed=true;}
   if(args.phase==='start'&&!started){tab=args.tab;panel=args.panel;}
   else if(args.phase!=='end'||!started||ended||tab!==args.tab||panel!==args.panel){note('boundary');state.changed=true;}
   if(!enabled(true)){note('enabled');if(started)state.changed=true;else unavailable();}
   if(state.available&&!state.changed){if(args.phase==='start')started=true;else ended=true;}
   return sample();
 },disconnect:()=>{
   observer.disconnect();roles=[];ancestors.clear();tab=null;panel=null;
 }};
}"""


_L10B_HISTORY = """(d) => {
 // corporate-l10b-history: source custody only, no business input/checked reads.
 const rootSelector='rshshr-corporate-income-tax-return',formSelector='rshshr-citr-l10b-form';
 const selectors=[rootSelector,formSelector],query=selectors.join(',');
 const state={available:d===document&&!d.querySelector(query),changed:false,complete:false};
 let root=null,form=null,tab=null,panel=null,view=null,started=false,ended=false,remaining=4096;
 const ancestors=new Set();
 const observer=new MutationObserver(records=>process(records));
 const unavailable=()=>{state.available=false;observer.disconnect();};
 const debit=()=>{if(--remaining<0){unavailable();return false;}return true;};
 const adopt=(node,removed)=>{
   if(!debit())return;
   const isRoot=node.matches(rootSelector),previous=isRoot?root:form;
   if(removed||(previous&&previous!==node)){state.changed=true;return;}
   if(isRoot)root=node;else form=node;
   let depth=0;
   for(let p=node.parentElement;p;p=p.parentElement){
     ancestors.add(p);if(++depth>64||ancestors.size>128){unavailable();break;}
   }
 };
 const inspect=(node,removed)=>{
   if(node.nodeType!==1)return false;
   let relevant=false;
   if(node.matches(query)){adopt(node,removed);relevant=true;}
   for(const child of node.querySelectorAll(query)){
     if(!state.available)break;adopt(child,removed);relevant=true;
   }
   return relevant;
 };
 const enabled=visible=>{
   if(!root||!form||!tab||!panel||!view||![root,form,tab,panel,view].every(e=>e.isConnected&&e.ownerDocument===d))return false;
   const li=tab.closest('li'),id=tab.getAttribute('aria-controls'),href=tab.getAttribute('href');
   if(!li||form.closest('.p-tabview')!==view||form.closest('.p-tabview-panel')!==panel||
      tab.closest('.p-tabview')!==view||!root.contains(view)||!id||panel.id!==id||
      [...view.querySelectorAll('[id]')].filter(e=>e.id===id).length!==1||
      tab.textContent.trim()!=='L10-B'||li.classList.contains('p-disabled')||
      tab.getAttribute('aria-disabled')==='true'||!(href===null||href===''||href==='#'||href==='#'+id))return false;
   if(!visible)return true;
   for(let p=form;p;p=p.parentElement){const s=getComputedStyle(p);
     if(p.hidden||s.display==='none'||s.visibility==='hidden'||s.visibility==='collapse')return false;}
   return !!form.getClientRects().length&&!!tab.getClientRects().length;
 };
 const snapshot=()=>{
   if(d!==document){state.changed=true;return false;}
   if(!state.available||!root||!form)return false;
   if(![root,form].every(e=>e.isConnected&&e.ownerDocument===d)||
      selectors.some((s,i)=>{const nodes=d.querySelectorAll(s);return nodes.length!==1||nodes[0]!==[root,form][i];})){
     state.changed=true;return false;
   }
   if(form.closest(rootSelector)!==root){unavailable();return false;}
   for(let p=form.parentElement;p&&p!==root;p=p.parentElement){
     if(p.localName.includes('-')&&(p.localName.endsWith('-form')||
        !/^(p-|ui-|rsh(shr)?-(citr|corporate)-)/.test(p.localName))){
       if(started)state.changed=true;else unavailable();return false;
     }
   }
   return true;
 };
 const process=records=>{
   if(!state.available)return;
   for(const record of records){
     if(record.type==='attributes'){
       if(!started)continue;
       const e=record.target,name=record.attributeName,li=tab&&tab.closest('li');
       if(e===li&&name==='class'&&((record.oldValue||'').split(/\\s+/).includes('p-disabled')||li.classList.contains('p-disabled')))
         state.changed=true;
       if(e===tab&&['aria-controls','aria-disabled','href'].includes(name)&&record.oldValue!==e.getAttribute(name))
         state.changed=true;
       if(e===panel&&name==='id'&&record.oldValue!==e.id)state.changed=true;
       if((e===tab||e===panel||e===li)&&!debit())break;
       continue;
     }
     let relevant=!!form&&(record.target===form||form.contains(record.target));
     for(const node of record.removedNodes){
       if(node.nodeType!==1)continue;
       if([root,form,tab,panel,view].some(e=>e&&(node===e||node.contains(e)))||ancestors.has(node)){
         state.changed=true;relevant=true;
       }
       if(inspect(node,true))relevant=true;
     }
     for(const node of record.addedNodes){if(!state.available)break;if(inspect(node,false))relevant=true;}
     if(relevant&&!debit())break;
   }
 };
 observer.observe(d,{subtree:true,childList:true,attributes:true,attributeOldValue:true,
                    attributeFilter:['class','aria-controls','aria-disabled','href','id']});
 const sample=()=>{
   process(observer.takeRecords());const valid=snapshot();
   if(started&&valid&&!enabled(false))state.changed=true;
   state.complete=!!(state.available&&!state.changed&&valid&&started&&ended);
   return {...state};
 };
 return {sample,bind:args=>{
   process(observer.takeRecords());if(!snapshot())return {...state};
   if(args.form!==form)state.changed=true;
   if(args.phase==='start'&&!started){tab=args.tab;panel=args.panel;view=form.closest('.p-tabview');}
   else if(args.phase!=='end'||!started||ended||tab!==args.tab||panel!==args.panel)state.changed=true;
   if(!enabled(true)){if(started)state.changed=true;else unavailable();}
   if(state.available&&!state.changed){if(args.phase==='start')started=true;else ended=true;}
   return sample();
 },disconnect:()=>{observer.disconnect();root=form=tab=panel=view=null;ancestors.clear();}};
}"""


_L10C_HISTORY = """(d) => {
 // corporate-l10c-history: a C-owned child, not a shared registry or B alias.
 const selectors=['rshshr-corporate-income-tax-return','rshshr-citr-main-form',
   'rshshr-citr-l10c-form','rsh-citr-l10c-grid1','ui-grid-offline','p-table','table'];
 const hosts=selectors.slice(0,4).join(','), candidates=selectors.join(',');
 const state={available:d===document&&!d.querySelector(hosts),changed:false,complete:false,why:''};
 let roles=Array(7).fill(null),ancestors=new Set(),controls=null,tab=null,panel=null;
 let started=false,ended=false,remaining=4096;
 const stop=why=>{state.available=false;state.why=why||'unknown';observer.disconnect();};
 const debit=()=>{if(--remaining<0){stop('budget');return false;}return true;};
 const inside=node=>roles[2]&&(node===roles[2]||roles[2].contains(node));
 const remember=node=>{let depth=0;for(let p=node.parentElement;p;p=p.parentElement){
   ancestors.add(p);if(++depth>64||ancestors.size>128){stop('ancestors');return;}}};
 const adopt=(node,index,removed)=>{
   if(!debit())return;
   if(removed||roles[index]&&roles[index]!==node){state.changed=true;return;}
   if(!roles[index]){roles[index]=node;remember(node);}
   if(!node.isConnected||node.ownerDocument!==d)state.changed=true;
 };
 const inspect=(node,target,removed)=>{
   if(node.nodeType!==1)return;
   const visit=element=>{
     const index=selectors.findIndex(selector=>element.matches(selector));
     if(index<4||inside(element)||inside(target)||roles.includes(element))adopt(element,index,removed);
     else if(!target.isConnected&&(roles.includes(target)||ancestors.has(target)))stop('target_disconnected');
   };
   if(node.matches(candidates))visit(node);
   for(const element of node.querySelectorAll(candidates)){if(remaining<0)break;visit(element);}
 };
 const process=records=>{
   if(!state.available)return;
   for(const record of records){
     if(record.type==='attributes'){
       // Keep transient disabled/re-enabled and original identity changes. No
       // input value, checked state, Angular instance or business text is read.
       if(record.attributeName==='class'){
         const li=tab&&tab.closest('li');
         if(record.target!==li||
            (record.oldValue||'').split(/\\s+/).includes('p-disabled')===li.classList.contains('p-disabled'))continue;
       }
       if(started&&(inside(record.target)&&record.target.closest('thead,tfoot')||
          roles.includes(record.target)||controls&&controls.includes(record.target)||
          record.target===tab||tab&&record.target===tab.closest('li'))){
         state.changed=true;if(!debit())break;
       }
       continue;
     }
     if(record.type==='characterData'){
       if(started&&inside(record.target)&&record.target.parentElement?.closest('thead,tfoot'))state.changed=true;
       continue;
     }
     if(started&&inside(record.target)&&record.target.closest('thead,tfoot'))state.changed=true;
     if(started&&inside(record.target)&&[...record.removedNodes,...record.addedNodes].some(node=>
       node.nodeType===1&&(node.matches('thead,tfoot')||node.querySelector('thead,tfoot'))))state.changed=true;
     for(const node of record.removedNodes){
       if(node.nodeType!==1)continue;
       if(inside(record.target)&&!roles[4]?.contains(record.target)&&
          (node.matches('input,p-radiobutton')||node.querySelector('input,p-radiobutton')))state.changed=true;
       if(roles.some(role=>role&&(node===role||node.contains(role)))||ancestors.has(node)||
          controls&&controls.some(control=>node===control||node.contains(control)))state.changed=true;
       inspect(node,record.target,true);
     }
     for(const node of record.addedNodes){inspect(node,record.target,false);if(remaining<0)break;}
     if(started&&inside(record.target)&&!record.target.closest('thead,tbody,tfoot')){
       if(!debit())break;
       // Unknown non-row/control restructuring is not reconstructed from its
       // final selectors after the fact.
       if(record.removedNodes.length)state.changed=true;
     }
     if(remaining<0)break;
   }
 };
 const observer=new MutationObserver(process);
 observer.observe(d,{childList:true,subtree:true,attributes:true,attributeOldValue:true,characterData:true,
   attributeFilter:['disabled','aria-disabled','aria-controls','href','id','class',
                    'formcontrolname','type','name','colspan','rowspan']});
 const snapshot=()=>{
   if(d!==document){state.changed=true;return false;}
   if(!state.available||roles.some(role=>!role))return false;
   // Reuse the existing parent structural reader in this same synchronous
   // sample, including the final C+clock RPC. Never trust an earlier parent.
   const owners=(""" + _COMPONENT_OWNERS + """)();
   if(owners.source_owner!==false||owners.detail_owner!==true){state.changed=true;return false;}
   if(roles.some(role=>!role.isConnected||role.ownerDocument!==d)){state.changed=true;return false;}
   const unique=selectors.slice(0,4).every((selector,index)=>{
     const nodes=d.querySelectorAll(selector);return nodes.length===1&&nodes[0]===roles[index];});
   if(!unique||roles[1].closest(selectors[0])!==roles[0]||
      roles[2].closest(selectors[0])!==roles[0]){state.changed=true;return false;}
   if(!roles[6].tHead||roles[6].tFoot&&roles[6].tFoot.rows.length){state.changed=true;return false;}
   for(let index=3;index<roles.length;index++){
     const owner=index===3?2:index-1;
     const nodes=roles[owner].querySelectorAll(selectors[index]);
     if(nodes.length!==1||nodes[0]!==roles[index]||
        roles[index].closest(selectors[owner])!==roles[owner]){state.changed=true;return false;}
     for(let p=roles[index].parentElement;p&&p!==roles[owner];p=p.parentElement){
       if(p.localName.includes('-')&&(p.localName.endsWith('-form')||
          !/^(p|ui|rsh-citr|rshshr-citr)-/.test(p.localName))){stop('owner_chain');return false;}
     }
   }
   const form=roles[2];
   const years=form.querySelectorAll('input[formcontrolname="PeriodYear"]');
   const tins=form.querySelectorAll('input[formcontrolname="CollectorTin"]');
   const radios=form.querySelectorAll('p-radiobutton[formcontrolname="Question"]');
   // Business controls are the form shell's inputs. Everything inside the
   // grid's ui-grid-offline (offline search box, row inputs, paginator) is
   // grid furniture, not an L10-C form control. Grid-root inputs stay counted
   // so an injected sibling is still rejected.
   const businessInputs=[...form.querySelectorAll('input')].filter(node=>!roles[4].contains(node));
   if(years.length!==1){stop('controls_years');return false;}
   if(tins.length!==1){stop('controls_tins');return false;}
   if(radios.length!==2){stop('controls_radios');return false;}
   // Clamp so a count above the allowlist ceiling still reports a reason
   // instead of being discarded and going silent again.
   if(businessInputs.length!==4){stop('controls_business_' + Math.min(businessInputs.length, 20));return false;}
   const inputs=[...radios].map(radio=>radio.querySelectorAll('input[type="radio"]'));
   if(inputs.some(nodes=>nodes.length!==1)){stop('radio_inputs');return false;}
   const current=[years[0],tins[0],...radios,...inputs.map(nodes=>nodes[0])];
   if(current.some(node=>node.closest(selectors[2])!==form)||
      current.filter(node=>node.localName==='input').some(node=>!node.disabled)){stop('current_controls');return false;}
   if(controls&&current.some((node,index)=>node!==controls[index])){state.changed=true;return false;}
   if(!controls)controls=current;
   return true;
 };
 const enabled=visible=>{
   if(!tab||!panel||!tab.isConnected||!panel.isConnected||
      tab.ownerDocument!==d||panel.ownerDocument!==d)return false;
   const form=roles[2],view=form.closest('.p-tabview'),li=tab.closest('li');
   const id=tab.getAttribute('aria-controls'),href=tab.getAttribute('href');
   if(!view||!li||!roles[0].contains(view)||form.closest('.p-tabview-panel')!==panel||
      tab.closest('.p-tabview')!==view||!panel.matches('.p-tabview-panel')||!id||panel.id!==id||
      view.querySelectorAll('[id="'+CSS.escape(id)+'"]').length!==1||
      tab.textContent.trim()!=='L10-C'||li.classList.contains('p-disabled')||
      tab.getAttribute('aria-disabled')==='true'||!(href===null||href===''||href==='#'||href==='#'+id))return false;
   if(!visible)return true;
   for(let p=form;p;p=p.parentElement){const style=getComputedStyle(p);
     if(p.hidden||style.display==='none'||style.visibility==='hidden'||style.visibility==='collapse')return false;}
   return !!form.getClientRects().length&&!!tab.getClientRects().length;
 };
 const sample=()=>{
   process(observer.takeRecords());
   const valid=snapshot();
   if(started&&valid&&!enabled(false))state.changed=true;
   state.complete=!!(state.available&&!state.changed&&valid&&started&&ended);
   return {...state};
 };
 return {sample,bind:args=>{
   process(observer.takeRecords());
   if(!snapshot())return {...state};
   if(args.form!==roles[2]||args.grid!==roles[3]||args.table!==roles[6])state.changed=true;
   if(args.phase==='start'&&!started){tab=args.tab;panel=args.panel;}
   else if(args.phase!=='end'||!started||ended||tab!==args.tab||panel!==args.panel)state.changed=true;
   if(!enabled(true)){if(started)state.changed=true;else stop('enabled');}
   if(state.available&&!state.changed){if(args.phase==='start')started=true;else ended=true;}
   return sample();
 },disconnect:()=>{observer.disconnect();roles=[];ancestors.clear();controls=null;tab=null;panel=null;}};
}"""


_L8_HISTORY = """(d) => {
 const rootSelector='rshshr-corporate-income-tax-return';
 const dependents='rshshr-citr-l7-form,rshshr-citr-l13a-form,rshshr-citr-l13b-form';
 const relevant=rootSelector+','+dependents;
 const state={initial_clear:d===document&&!d.querySelector(relevant),
   root_seen:false,root_changed:false,dependent_seen:false};
 let root=null,remaining=4096;
 const visit=(node,removed)=>{
   if(--remaining<0){state.initial_clear=false;return;}
   if(node.nodeType!==1)return;
   if(node.matches(dependents))state.dependent_seen=true;
   if(node.matches(rootSelector)){
     if(removed)state.root_changed=true;
     else if(root&&root!==node)state.root_changed=true;
     else {root=node;state.root_seen=true;}
   }
 };
 // Only the L8 root and a dependent form are L8 evidence; a large but clean
 // grid render must not exhaust the budget. Unrelated nodes are not visited.
 const inspect=(node,removed)=>{
   if(node.nodeType!==1)return;
   const hits=node.matches(relevant)?[node]:[];
   for(const el of node.querySelectorAll(relevant))hits.push(el);
   for(const el of hits){if(!state.initial_clear)break;visit(el,removed);}
 };
 const process=records=>{
   if(!state.initial_clear)return;
   for(const record of records){
     for(const node of record.removedNodes){inspect(node,true);if(!state.initial_clear)break;}
     for(const node of record.addedNodes){inspect(node,false);if(!state.initial_clear)break;}
     if(!state.initial_clear)break;
   }
 };
 const observer=new MutationObserver(process);
 observer.observe(d,{childList:true,subtree:true});
 return {sample:()=>{
   process(observer.takeRecords());
   if(state.initial_clear&&root&&(!root.isConnected||root.ownerDocument!==d))state.root_changed=true;
   return {...state};
 },disconnect:()=>observer.disconnect()};
}"""


def _secret_key(value):
    return re.sub(r'[^a-z0-9]', '', value.casefold()) in _SECRET_KEYS


def _json(raw):
    return json.loads(raw, object_pairs_hook=_object_pairs, parse_constant=_reject_constant)


class _PrivacyNestingError(ValueError):
    """The privacy scan reached its depth limit."""


class _EmbeddedJsonPrivacyError(ValueError):
    """A JSON-like string could not be decoded for privacy inspection."""


def _json_response_error_category(error, *, inspecting_privacy):
    if inspecting_privacy:
        return {
            _PrivacyNestingError: 'privacy_nesting',
            _EmbeddedJsonPrivacyError: 'privacy_embedded_json',
        }.get(type(error), 'privacy_inspection')
    if isinstance(error, json.JSONDecodeError):
        return 'syntax'
    if isinstance(error, UnicodeError):
        return 'encoding'
    if isinstance(error, JsonSafetyError):
        return 'strict_policy'
    if isinstance(error, RecursionError):
        return 'nesting'
    return 'decoder_value'


_OBSERVATION_KEYS = ('url', 'method', 'frame_url', 'sequence', 'request_json', 'status')


class _FrozenDict(dict):
    """Read-only JSON object shared by internal observation snapshots."""
    __slots__ = ()

    def _immutable(self, *args, **kwargs):
        raise TypeError('Capture observation metadata is read-only')

    __setitem__ = __delitem__ = clear = pop = popitem = setdefault = update = __ior__ = _immutable

    def copy(self):
        return _copy_observation_value(self)

    __copy__ = copy

    def __deepcopy__(self, memo):
        return _copy_observation_value(self)


class _FrozenList(list):
    """Read-only JSON array shared by internal observation snapshots."""
    __slots__ = ()

    def _immutable(self, *args, **kwargs):
        raise TypeError('Capture observation metadata is read-only')

    __setitem__ = __delitem__ = __iadd__ = __imul__ = _immutable
    append = clear = extend = insert = pop = remove = reverse = sort = _immutable

    def copy(self):
        return _copy_observation_value(self)

    __copy__ = copy

    def __deepcopy__(self, memo):
        return _copy_observation_value(self)


def _freeze_observation_value(value):
    if isinstance(value, (_FrozenDict, _FrozenList)):
        return value
    if isinstance(value, dict):
        frozen = _FrozenDict()
        for key, item in value.items():
            dict.__setitem__(frozen, key, _freeze_observation_value(item))
        return frozen
    if isinstance(value, list):
        frozen = _FrozenList()
        for item in value:
            list.append(frozen, _freeze_observation_value(item))
        return frozen
    return value


def _copy_observation_value(value):
    """Copy JSON-shaped metadata without a JSON encode/decode round trip."""
    if isinstance(value, dict):
        return {key: _copy_observation_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_copy_observation_value(item) for item in value]
    return value


def _scoped_observations(capture):
    """Use the internal read-only snapshot view when available."""
    reader = getattr(capture, '_bound_observations', None)
    return reader() if callable(reader) else capture.request_observations()


def _has_secret(value, depth=0):
    if depth > 64:
        raise _PrivacyNestingError('JSON nesting exceeds capture privacy inspection')
    if isinstance(value, dict):
        return any(_secret_key(key) or _has_secret(item, depth + 1) for key, item in value.items())
    if isinstance(value, list):
        return any(_has_secret(item, depth + 1) for item in value)
    if isinstance(value, str):
        if _SECRET_TEXT.search(value):
            return True
        # Embedded and doubly encoded form JSON has the same privacy boundary.
        text = value.lstrip()
        if text.startswith(('{', '[', '"')):
            try:
                decoded = _json(text)
            except (ValueError, JsonSafetyError, RecursionError):
                raise _EmbeddedJsonPrivacyError('Embedded JSON cannot be safely privacy inspected') from None
            return decoded != value and _has_secret(decoded, depth + 1)
    return False


def _safe_url(value):
    if not _trusted_origin(value):
        return False
    parsed = urlparse(value)
    if parsed.fragment or _SECRET_TEXT.search(unquote(value)):
        return False
    try:
        return not any(_secret_key(unquote(key)) or _has_secret(item)
                       for key, item in parse_qsl(parsed.query, keep_blank_values=True))
    except (ValueError, JsonSafetyError, RecursionError):
        return False


def _ordinary_directory(path):
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode)
            or getattr(info, 'st_file_attributes', 0) & 0x400):
        raise ValueError('Private capture ancestor is not an ordinary directory')
    return info.st_dev, info.st_ino


def _valid_l10a_receipt(receipt, descriptors, successful, route):
    def verified(item):
        return (type(item.get('sequence')) is int and (item.get('url'), item['sequence']) in successful
                and item.get('method') == 'GET' and 'request_json' in item and item['request_json'] is None
                and type(item.get('status')) is int and item['status'] == 200
                and item.get('frame_url') == route)

    country = receipt['country_sequence']
    acquired = receipt['responses']
    matches = [item for item in descriptors if item.get('sequence') == country]
    if (len(matches) != 1 or matches[0].get('url') != CORPORATE_COUNTRY_REFERENCE_URL
            or not verified(matches[0]) or country >= min(acquired.values())):
        return False
    for url, sequence in acquired.items():
        matching = [item for item in descriptors if item.get('url') == url or item.get('sequence') == sequence]
        if (len(matching) != 1 or matching[0].get('url') != url or matching[0].get('sequence') != sequence
                or not verified(matching[0]) or matching[0]['bytes'] > L10A_CATALOG_MAX_BYTES):
            return False
    return True


def _valid_induk_rate_receipt(receipt, descriptors, successful, route):
    url = CORPORATE_INDUK_REFERENCE_URLS['CIT_TAX_RATE']
    if not isinstance(receipt, dict) or set(receipt) != {url}:
        return False
    sequence = receipt[url]
    matches = [item for item in descriptors if item.get('url') == url
               or item.get('sequence') == sequence]
    return (type(sequence) is int and sequence > 0 and len(matches) == 1
            and matches[0].get('url') == url and matches[0].get('sequence') == sequence
            and matches[0].get('method') == 'GET' and 'request_json' in matches[0]
            and matches[0]['request_json'] is None and type(matches[0].get('status')) is int
            and matches[0]['status'] == 200 and matches[0].get('frame_url') == route
            and type(matches[0].get('bytes')) is int
            and 0 < matches[0]['bytes'] <= INDUK_RATE_CATALOG_MAX_BYTES
            and (url, sequence) in successful)


_MASA_FAMILY_ALIASES = {
    'ppn': 'PPN',
    'PPN': 'PPN',
    'unifikasi': 'PPh Unifikasi',
    'PPh Unifikasi': 'PPh Unifikasi',
    'pph21': 'PPh Pasal 21/26',
    'PPh Pasal 21/26': 'PPh Pasal 21/26',
}
_ALL_MASA_FAMILIES = frozenset({'PPN', 'PPh Unifikasi', 'PPh Pasal 21/26'})
_MASA_REVIEWED_GRID_SIZES = (10, 25, 50, 100, 250, 500)
_MASA_REQUIRED_QUERY_KEYS = frozenset({'ReturnSheetRecordId', 'First', 'Rows', 'Filters'})
_MASA_ALLOWED_QUERY_KEYS = _MASA_REQUIRED_QUERY_KEYS | frozenset({'SortField', 'SortOrder', 'LanguageId'})
# Live PPN loadndvat grid POSTs also carry the portal's Normal-VAT kind flag.
# The reviewed PPN flow admits only literal true; Unifikasi/PPh21 never send it.
_MASA_PPN_LOADNDVAT_EXTRA_KEYS = frozenset({'IsNormalVAT'})
_MASA_PROBE_PAGE_SIZE = 100
# Reviewed single-request passive endpoints (issue #662). Direct acquisition
# fires only when the natural request was never observed; the dispatched
# body is fixed below and the reply must match observer custody byte-for-byte.
_MASA_PRIMARY_ROLES = {
    'PPN': (ORIGIN + '/returnsheet/api/prefillreturnsheet/nvat', 'RecordId'),
    'PPh Unifikasi': (ORIGIN + '/returnsheet/api/prefillreturnsheet/withholding-tax', 'RecordId'),
    'PPh Pasal 21/26': (ORIGIN + '/returnsheet/api/prefillreturnsheet/article-2126', 'RecordId'),
}
_MASA_PPN_FOOTER_ENDPOINT = ORIGIN + '/returnsheet/api/loadndvat/lc-grid/footer'
_MASA_BRANCH_SUMMARY_ENDPOINT = ORIGIN + '/returnsheet/api/loadarticle2126/branchid-summary-grid'


def _masa_api_families(value):
    """Resolve explicit opt-in Masa/PPh21 direct-grid families."""
    if value is False or value is None:
        return frozenset()
    if value is True or value == 'all':
        return _ALL_MASA_FAMILIES
    if isinstance(value, str):
        mapped = _MASA_FAMILY_ALIASES.get(value)
        if mapped is None:
            raise ValueError('Unsupported Masa direct-grid family')
        return frozenset({mapped})
    if isinstance(value, (list, tuple, set, frozenset)):
        resolved = set()
        for item in value:
            mapped = _MASA_FAMILY_ALIASES.get(item) if isinstance(item, str) else None
            if mapped is None:
                raise ValueError('Unsupported Masa direct-grid family')
            resolved.add(mapped)
        return frozenset(resolved)
    raise ValueError('Unsupported Masa direct-grid family')


def _masa_grid_roles():
    """Exact reviewed online paginated Masa/PPh21 grid owners and ordinals."""
    from coretax_masa_bindings import FORMS as MASA_FORMS
    from coretax_pph21_observer import FORMS as PPH21_FORMS

    roles = {}
    for tax, prefix, event in (
        ('PPN', '/returnsheet/api/loadndvat/', 'masa.ppn_direct_acquisition'),
        ('PPh Unifikasi', '/returnsheet/api/loadwtr/', 'masa.unifikasi_direct_acquisition'),
    ):
        ordinal = 0
        for form_selector, grid_roles in MASA_FORMS[tax].values():
            for grid_selector, suffix in grid_roles:
                ordinal += 1
                roles[(tax, ORIGIN + prefix + suffix + '-grid')] = (
                    form_selector, grid_selector, len(grid_roles), None, ordinal, event,
                )
    ordinal = 0
    for form_selector, container, grid_roles in PPH21_FORMS.values():
        for index, (suffix, _group) in enumerate(grid_roles):
            ordinal += 1
            roles[('PPh Pasal 21/26', ORIGIN + '/returnsheet/api/loadarticle2126/' + suffix + '-grid')] = (
                form_selector, container, len(grid_roles), index, ordinal, 'pph21.direct_acquisition',
            )
    return roles


def _masa_reviewed_grid_query(query, record_id, *, ppn_normal_vat=False):
    """Admit only the exact observed unfiltered default-order Masa/PPh21 read.

    ``ppn_normal_vat`` admits the PPN-only ``IsNormalVAT`` kind flag on
    loadndvat grid seeds. It is optional but, when present, must be literal
    ``true`` to match the reviewed Normal-VAT observer/projection contract;
    Unifikasi/PPh21 never send the key and keep refusing it.
    """
    from coretax_json import _UnsupportedMetadata

    if isinstance(query, dict) and 'ReturnSheetRecordId' in query:
        if type(query['ReturnSheetRecordId']) is not str or query['ReturnSheetRecordId'] != record_id:
            raise JsonSafetyError('Observed direct Masa grid belongs to a different selected return')
    allowed_keys = _MASA_ALLOWED_QUERY_KEYS
    if ppn_normal_vat:
        allowed_keys = allowed_keys | _MASA_PPN_LOADNDVAT_EXTRA_KEYS
    if (not isinstance(query, dict)
            or not _MASA_REQUIRED_QUERY_KEYS <= set(query) <= allowed_keys
            or query['Filters'] != []
            or type(query['First']) is not int or query['First'] < 0
            or type(query['Rows']) is not int or query['Rows'] not in _MASA_REVIEWED_GRID_SIZES
            or query['First'] % query['Rows'] != 0
            or ('SortField' in query and query['SortField'] != '')
            or ('SortOrder' in query and (type(query['SortOrder']) is not int or query['SortOrder'] != 1))
            or ('LanguageId' in query and query['LanguageId'] != 'id-ID')):
        raise _UnsupportedMetadata('unsupported_direct_masa_grid_query')
    if ppn_normal_vat and 'IsNormalVAT' in query and query['IsNormalVAT'] is not True:
        raise _UnsupportedMetadata('unsupported_direct_masa_grid_query')
    return dict(query)


class _CaptureBindingMixin:
    """Cohesive DetailJsonCapture behavior; no instance state of its own."""

    def _detail_matches(self, value):
        if not _safe_url(value) or not urlparse(value).path.startswith('/returnsheets/'):
            return False
        parts = urlparse(value).path.split('/')
        return self.taxpayer_id in parts and self.record_id in parts
    def _component_detail_matches(self, value):
        if not self._detail_matches(value):
            return False
        parsed = urlparse(value)
        return (not parsed.params and parsed.query == 'view=true' and not parsed.fragment and re.fullmatch(
            r'/returnsheets/id-ID/corporate-income-tax-return/' + re.escape(self.taxpayer_id)
            + '/' + re.escape(self.record_id) + r'/ICT_RCIT/[^/%\\]+', parsed.path) is not None)
    def _component_probe(self, operation, check_cancel=None):
        self._cancel(check_cancel)
        try:
            value = operation()
        except Exception:
            # Driver failure is unavailable proof; no exception text is forwarded.
            value = None
        self._cancel(check_cancel)
        return value
    def bind_detail_page(self, detail):
        self._cancel()
        if (not self._active or detail.context is not self.context or detail.is_closed()
                or not self._detail_matches(detail.url)
                or detail is not self.page and detail.opener() is not self.page):
            raise JsonSafetyError('Detail page does not belong to this selected capture attempt')
        if self._bound is not None and self._bound is not detail:
            raise JsonSafetyError('Detail page changed inside a capture attempt')
        self._bound = detail
        self._bound_url = detail.url
        if self.masa_api_first:
            from playwright.sync_api import Error as PlaywrightError
            from coretax_portal_request import dispose_owned_document
            if self._masa_document is not None:
                dispose_owned_document(self._masa_document)
                self._masa_document = None
            try:
                self._masa_document = detail.evaluate_handle('() => document')
            except PlaywrightError:
                self._cancel()
                self._masa_document = None
        self._observations = [item for item in self._observations if item['target'] is detail]
        for request, entry in list(self._requests.items()):
            if entry['target'] is not detail:
                self._requests.pop(request)
                self._counts['excluded'] += 1
    def _verify_binding(self):
        if (not self._active or self._bound is None or self._bound.is_closed()
                or self._bound.context is not self.context or self._bound.url != self._bound_url
                or not self._detail_matches(self._bound.url)):
            raise BindingLostError('Verified detail page binding changed or is missing')
    def _binding_intact(self):
        """Non-raising binding check for finalization; loss only voids custody."""
        return (self._active and self._bound is not None and not self._bound.is_closed()
                and self._bound.context is self.context and self._bound.url == self._bound_url
                and self._detail_matches(self._bound.url))
    def _write(self, name, raw, check_cancel=None):
        self._cancel(check_cancel)
        directory = self.folder / self._relative
        self._hold(directory)
        path = directory / name
        with path.open('xb') as stream:
            for offset in range(0, len(raw), 65536):
                self._cancel(check_cancel)
                stream.write(raw[offset:offset + 65536])
            self._cancel(check_cancel)
        self._hold(directory)
        return path.relative_to(self.folder).as_posix()
    def _process(self, entry, deadline, check_cancel, *, maximum_bytes=None) -> bytes | None:
        self._cancel(check_cancel)
        self._verify_binding()
        response = entry['response']
        if response is None:
            self._reason('response-metadata-unavailable')
            return None
        maximum = self._limits['body_bytes']
        if maximum_bytes is not None:
            maximum = min(maximum, maximum_bytes)
        l4_dispatch = self._l4_dispatch_boundaries.get(entry['url'])
        l10a_dispatch = self._l10a_dispatch_boundaries.get(entry['url'])
        active_l4 = l4_dispatch is not None and entry['sequence'] > l4_dispatch
        if active_l4:
            maximum = min(maximum, L4_CATALOG_MAX_BYTES)
        if l10a_dispatch is not None and entry['sequence'] > l10a_dispatch:
            maximum = min(maximum, L10A_CATALOG_MAX_BYTES)
        rate_dispatch = self._induk_rate_dispatch_boundaries.get(entry['url'])
        active_rate = rate_dispatch is not None and entry['sequence'] > rate_dispatch
        if active_rate:
            maximum = min(maximum, INDUK_RATE_CATALOG_MAX_BYTES)
        raw = self._read_response_body(response, entry.get('content_length'), maximum, deadline, check_cancel)
        if raw is None:
            return None
        inspecting_privacy = False
        try:
            payload = _json(raw)
            inspecting_privacy = True
            secret = _has_secret(payload)
        except (ValueError, JsonSafetyError, RecursionError, UnicodeError) as exc:
            self._reason('invalid-json')
            diagnostics.record('json.response_rejected', level='WARNING',
                               failed_endpoint_role=self._failed_endpoint_role(entry['url'].partition('?')[0]),
                               json_response_http_status=entry.get('status'),
                               json_response_error_category=_json_response_error_category(
                                   exc, inspecting_privacy=inspecting_privacy))
            return None
        if secret:
            self._reason('secret-body')
            return None
        successful = isinstance(payload, dict) and payload.get('IsSuccessful') is True
        if entry['url'] in _L10A_CATALOG_EVIDENCE_URLS and successful:
            self._l10a_successful_envelopes.add((entry['url'], entry['sequence']))
        del payload
        self._cancel(check_cancel)
        self._verify_binding()
        relative = self._write(f'response-{len(self._responses) + 1:04d}.json', raw, check_cancel)
        self._responses.append({'relative_path': relative, 'bytes': len(raw),
                                'sha256': hashlib.sha256(raw).hexdigest(),
                                'url': entry['url'], 'method': entry['method'], 'status': entry['status'],
                                'frame_url': entry['frame_url'], 'sequence': entry['sequence'],
                                'attempt': self.attempt, 'record_id': self.record_id,
                                'scope': list(self.scope), 'request_json': entry['request_json'],
                                'identity_validated': False})
        self._counts['accepted'] += 1
        if active_l4 and successful:
            self._l4_successful_envelopes.add((entry['url'], entry['sequence']))
        if active_rate and successful:
            self._induk_rate_successful_envelopes.add((entry['url'], entry['sequence']))
        return raw
    def _bound_observations(self):
        """Internal six-field snapshots for the currently bound page.

        Scalar fields are copied per call while request_json shares an immutable
        view, so polling sees status updates but cannot mutate captured data.
        """
        self._cancel()
        self._verify_binding()
        bound = self._bound
        snapshots = []
        for item in self._observations:
            if item['target'] is not bound:
                continue
            request_json = item.get('request_json')
            if not isinstance(request_json, (_FrozenDict, _FrozenList)):
                request_json = _freeze_observation_value(request_json)
            snapshots.append({
                'url': item.get('url'),
                'method': item.get('method'),
                'frame_url': item.get('frame_url'),
                'sequence': item.get('sequence'),
                'request_json': request_json,
                'status': item.get('status'),
            })
        return snapshots

    def request_observations(self):
        """Expose detached bounded metadata for this attempt, including excluded replies."""
        try:
            snapshots = self._bound_observations()
        except BindingLostError:
            # Previously bound, detached metadata only: negative identity
            # checks still run on a refused attempt without touching the
            # lost page. No live page state is consulted here. Available
            # both before drain (bound page object retained) and after.
            if self._bound is None:
                raise
            bound = self._bound
            snapshots = []
            for item in self._observations:
                if item['target'] is not bound:
                    continue
                request_json = item.get('request_json')
                if not isinstance(request_json, (_FrozenDict, _FrozenList)):
                    request_json = _freeze_observation_value(request_json)
                snapshots.append({
                    'url': item.get('url'), 'method': item.get('method'),
                    'frame_url': item.get('frame_url'), 'sequence': item.get('sequence'),
                    'request_json': request_json, 'status': item.get('status')})
        return [{key: _copy_observation_value(item.get(key)) for key in _OBSERVATION_KEYS}
                for item in snapshots]

class _ComponentLifetimeMixin:
    """Cohesive DetailJsonCapture behavior; no instance state of its own."""

    def _mark_binding_lost(self):
        # A known component detour or replacement POST stays fatal even when
        # availability loss also makes the verified binding unusable.
        if self._component_invalid:
            raise JsonSafetyError('Observed submitted component lifetime changed')
        self._reason('binding-lost')
    def begin_readonly_view(self):
        """Called only after the controller inspects one exact View control."""
        self._cancel()
        if self._view_called:
            raise JsonSafetyError('Inspected View authorization cannot be reused')
        self._view_called = True
        if (not self._active or not self._corporate or self.page.url != self.source_url
                or self.source_url != ORIGIN + '/returnsheets/id-ID/submitted-returnsheets/' + self.taxpayer_id
                or getattr(self.context, '_spt_financial_route_policy', None) != 'service_workers_blocked'):
            return None
        self._component_listener = self._on_component_navigation
        try:
            self.page.on('framenavigated', self._component_listener)
        except Exception:
            self._component_listener = None
            self._cancel()
            return None
        def retain_document():
            self._component_document = self.page.evaluate_handle('() => document')
            return self._component_document
        self._component_probe(retain_document)
        if self._component_document is None:
            return None
        self._l10d_history.arm(self._component_document, self._cancel)
        def retain_l7_history():
            # Retain before the post-RPC Stop check so close owns the handle
            # even when cancellation arrives with the installation reply.
            self._l7_history = self._component_document.evaluate_handle(_L7_HISTORY)
            return self._l7_history
        self._l7_probe(retain_l7_history)
        self._l7_arm_state()
        def retain_l10b_history():
            self._l10b_history = self._component_document.evaluate_handle(_L10B_HISTORY)
            return self._l10b_history
        self._l7_probe(retain_l10b_history)
        def retain_l8_history():
            self._l8_history = self._component_document.evaluate_handle(_L8_HISTORY)
            return self._l8_history
        self._component_probe(retain_l8_history)
        def retain_l10c_history():
            self._l10c_history = self._component_document.evaluate_handle(_L10C_HISTORY)
            return self._l10c_history
        self._l10c_probe(retain_l10c_history)
        self._l8_history = self._component_probe(
            lambda: self._component_document.evaluate_handle(_L8_HISTORY))
        owners = self._component_probe(lambda: self.page.evaluate(_COMPONENT_OWNERS))
        same = self._component_probe(lambda: self._component_document.evaluate('(d) => d === document'))
        if owners != {'source_owner': True, 'detail_owner': False} or same is not True:
            return None
        self._component_started = True
        if self.page.url != self.source_url or self._component_transitions:
            self._component_invalid = True
        return None
    def _on_component_navigation(self, frame):
        if not self._active or self._result is not None:
            return
        try:
            if frame is not self.page.main_frame:
                return
            self._component_transitions += 1
            if self._component_transitions != 1 or not self._component_detail_matches(frame.url):
                self._component_invalid = True
            else:
                self._component_target = frame.url
        except Exception:
            self._component_invalid = True
    def observe_component_lifetime(self, *, check_cancel=None):
        """Value-free retained Document and structural owner evidence only."""
        self._cancel(check_cancel)
        self._verify_binding()
        if not self._component_started:
            return None
        if self._component_invalid:
            raise JsonSafetyError('Observed submitted component lifetime changed')
        if (self._component_document is None or self._bound is not self.page
                or self._component_transitions != 1 or self._component_target != self._bound_url):
            return None
        same_before = self._component_probe(
            lambda: self._component_document.evaluate('(d) => d === document'), check_cancel)
        owners = self._component_probe(lambda: self.page.evaluate(_COMPONENT_OWNERS), check_cancel)
        same_after = self._component_probe(
            lambda: self._component_document.evaluate('(d) => d === document'), check_cancel)
        self._verify_binding()
        if (same_before is False or same_after is False or self._component_invalid
                or self._component_observed and owners != {'source_owner': False, 'detail_owner': True}):
            raise JsonSafetyError('Observed submitted component lifetime changed')
        if same_before is not True or same_after is not True or owners != {'source_owner': False, 'detail_owner': True}:
            return None
        proof = _capture_component_lifetime({'attempt': self.attempt,
            'kind': 'corporate-submitted-spa-v1', 'record_id': self.record_id,
            'source_url': self.source_url, 'detail_url': self._bound_url,
            'transition_count': 1, 'same_document': True, 'source_owner': True, 'detail_owner': True},
            attempt=self.attempt, record_id=self.record_id, source_url=self.source_url, detail_url=self._bound_url)
        self._component_observed = True
        return proof
    def observe_l8_lifetime(self, *, check_cancel=None):
        """Stronger L8-only structural history, armed before the inspected View."""
        self._l8_refusal = None
        self._cancel(check_cancel)
        self._verify_binding()
        self._l8_requested = True
        if self.observe_component_lifetime(check_cancel=check_cancel) is None:
            self._l8_refusal = 'l8_component_lifetime'
            return None
        if self._l8_history is None:
            self._l8_refusal = 'l8_history_missing'
            return None
        state = self._component_probe(lambda: self._l8_history.evaluate('(h) => h.sample()'), check_cancel)
        self._verify_binding()
        if (not isinstance(state, dict) or set(state) != {
                'initial_clear', 'root_seen', 'root_changed', 'dependent_seen'}
                or any(type(value) is not bool for value in state.values())):
            self._l8_refusal = 'l8_state_shape'
            return None
        if state['root_changed']:
            raise JsonSafetyError('Observed corporate L8 root history changed')
        if not state['initial_clear']:
            self._l8_refusal = 'l8_not_clear'
            return None
        if not state['root_seen']:
            self._l8_refusal = 'l8_no_root'
            return None
        if state['dependent_seen']:
            self._l8_refusal = 'l8_dependent'
            return None
        self._l8_refusal = None
        return _capture_l8_lifetime({'kind': 'corporate-l8-spa-v1', 'attempt': self.attempt,
            'record_id': self.record_id, 'source_url': self.source_url, 'detail_url': self._bound_url,
            'fresh_root': True, 'stable_root': True, 'no_dependent_forms': True},
            attempt=self.attempt, record_id=self.record_id,
            source_url=self.source_url, detail_url=self._bound_url)
    def l8_refusal_reason(self):
        """Bounded enum naming the L8 guard that refused, or None."""
        return self._l8_refusal
    def l8_refuse(self, reason):
        """Record a finite L8 guard name; never a value, URL, or digest."""
        self._l8_refusal = reason

class _L7L10BLifetimeMixin:
    """Cohesive DetailJsonCapture behavior; no instance state of its own."""

    def _l7_probe(self, operation, check_cancel=None):
        self._cancel(check_cancel)
        try:
            value = operation()
        except JsonSafetyError:
            self._cancel(check_cancel)
            raise
        except Exception:
            value = None
        self._cancel(check_cancel)
        return value
    def _l7_state(self, state):
        if (not isinstance(state, dict) or set(state) != {'available', 'changed', 'complete'}
                or any(type(value) is not bool for value in state.values())):
            self._l7_unavailable = True
            return None
        if state['changed']:
            raise JsonSafetyError('Observed corporate L7 child history changed')
        if not state['available']:
            self._l7_unavailable = True
        return state
    def _l10b_state(self, state):
        if (not isinstance(state, dict) or set(state) != {'available', 'changed', 'complete'}
                or any(type(value) is not bool for value in state.values())):
            self._l10b_unavailable = True
            return None
        if state['changed']:
            raise JsonSafetyError('Observed corporate L10-B child history changed')
        if not state['available']:
            self._l10b_unavailable = True
        return state
    def bind_l10b_structure(self, form, tab, panel, *, phase, check_cancel=None):
        """Retain real original owners at both enabled observation boundaries."""
        if phase not in ('start', 'end'):
            raise ValueError('Unknown L10-B structural boundary')
        self._l10b_requested = True
        if self.observe_component_lifetime(check_cancel=check_cancel) is None or self._l10b_history is None:
            return False
        handles = {}
        try:
            for name, locator in (('form', form), ('tab', tab), ('panel', panel)):
                def retain():
                    handles[name] = locator.element_handle()
                    return handles[name]
                if self._l7_probe(retain, check_cancel) is None:
                    self._l10b_unavailable = True
                    return False
            state = self._l10b_state(self._l7_probe(lambda: self._l10b_history.evaluate(
                '(h,args) => h.bind(args)', {**handles, 'phase': phase}), check_cancel))
            self._verify_binding()
            if self.observe_component_lifetime(check_cancel=check_cancel) is None:
                return False
            return bool(not self._l10b_unavailable and state and state['available']
                        and (phase == 'start' or state['complete']))
        finally:
            for handle in reversed(list(handles.values())):
                if handle is not None:
                    try:
                        handle.dispose()
                    except Exception:  # nosec B110 - Owned cleanup preserves Stop and original failure.
                        pass
    def observe_l10b_lifetime(self, *, check_cancel=None):
        self._l10b_requested = True
        if self.observe_component_lifetime(check_cancel=check_cancel) is None or self._l10b_history is None:
            return None
        state = self._l10b_state(self._l7_probe(
            lambda: self._l10b_history.evaluate('(h) => h.sample()'), check_cancel))
        self._verify_binding()
        if self._component_invalid:
            raise JsonSafetyError('Observed submitted component lifetime changed')
        # Candidate only. Drain later samples ALL requested children and the
        # parent together, in its final synchronous browser RPC.
        if self._l10b_unavailable or not state or not state['complete']:
            return None
        return _capture_l10b_lifetime({'kind': 'corporate-l10b-spa-v1', 'attempt': self.attempt,
            'record_id': self.record_id, 'source_url': self.source_url, 'detail_url': self._bound_url,
            'fresh_root': True, 'fresh_form': True, 'stable_root': True,
            'stable_form': True, 'enabled_boundaries': True}, attempt=self.attempt,
            record_id=self.record_id, source_url=self.source_url, detail_url=self._bound_url)
    def _l7_gate(self, name):
        # Fixed enum only; the optional L7 proof must name its own refusal.
        diagnostics.record('corporate.l7_capture_gate', corporate_l7_capture_gate=name)
        return False
    def _l7_arm_state(self):
        """Record only the fixed arming precondition of the optional L7 history."""
        history = self._l7_history
        if history is None:
            diagnostics.record('corporate.l7_history_arm', corporate_l7_history_arm='unsupported')
            return
        try:
            reason = history.evaluate('(h) => h.why()')
        except Exception:  # nosec B110 - Optional instrumentation must not replace Stop.
            diagnostics.record('corporate.l7_history_arm', corporate_l7_history_arm='unsupported')
            return
        name = {'ok': 'clear', 'initial': 'occupied', 'document': 'document'}.get(reason, 'unsupported')
        diagnostics.record('corporate.l7_history_arm', corporate_l7_history_arm=name)
    def bind_l7_structure(self, form, grid, table, tab, panel, *, phase, check_cancel=None):
        """Bind real held nodes twice; never adopt replacements after start."""
        self._cancel(check_cancel)
        if phase not in ('start', 'end'):
            raise ValueError('Unknown L7 structural boundary')
        self._l7_requested = True
        component = self.observe_component_lifetime(check_cancel=check_cancel)
        if component is None:
            return self._l7_gate('component')
        if self._l7_history is None:
            return self._l7_gate('history')
        if self._l7_unavailable:
            return self._l7_gate('flagged')
        history = self._l7_history
        handles = {}
        try:
            for key, locator in (('form', form), ('grid', grid), ('table', table), ('tab', tab), ('panel', panel)):
                self._cancel(check_cancel)
                def retain_element():
                    handles[key] = locator.element_handle()
                    return handles[key]
                handle = self._l7_probe(retain_element, check_cancel)
                if handle is None:
                    self._l7_unavailable = True
                    return self._l7_gate('handle_' + key)
                handles[key] = handle
            state = self._l7_probe(lambda: history.evaluate(
                '(h,args) => h.bind(args)', {**handles, 'phase': phase}), check_cancel)
            self._verify_binding()
            state = self._l7_state(state)
            if state is None:
                return self._l7_gate('state_malformed')
            if not state['available']:
                try:
                    reason = history.evaluate('(h) => h.why()')
                except JsonSafetyError:
                    raise
                except Exception:
                    return self._l7_gate('js_no_method')
                self._cancel(check_cancel)
                name = 'js_' + reason if type(reason) is str and reason in _L7_JS_REASONS else 'js_unknown'
                return self._l7_gate(name)
            component = self.observe_component_lifetime(check_cancel=check_cancel)
            if component is None:
                return self._l7_gate('component_end')
            if phase == 'end' and not state['complete']:
                return self._l7_gate('incomplete')
            return True
        finally:
            for handle in reversed(list(handles.values())):
                if handle is None:
                    continue
                try:
                    handle.dispose()
                except Exception:  # nosec B110 - Cleanup cannot replace Stop or safety refusal.
                    pass
    def observe_l7_lifetime(self, *, check_cancel=None):
        """Candidate only: drain resamples independently inside its final fence."""
        self._cancel(check_cancel)
        self._l7_requested = True
        component = self.observe_component_lifetime(check_cancel=check_cancel)
        if component is None or self._l7_history is None:
            return None
        state = self._l7_probe(lambda: self._l7_history.evaluate('(h) => h.sample()'), check_cancel)
        self._verify_binding()
        state = self._l7_state(state)
        component = self.observe_component_lifetime(check_cancel=check_cancel)
        if (component is None or state is None or self._l7_unavailable
                or not state['available'] or not state['complete']):
            return None
        return _capture_l7_lifetime({'kind': 'corporate-l7-spa-v1', 'attempt': self.attempt,
            'record_id': self.record_id, 'source_url': self.source_url, 'detail_url': self._bound_url,
            **dict.fromkeys(('fresh_root', 'fresh_l7', 'stable_root', 'stable_form',
                             'stable_grid', 'stable_table', 'enabled_boundaries'), True)},
            attempt=self.attempt, record_id=self.record_id,
            source_url=self.source_url, detail_url=self._bound_url)

class _L10CLifetimeMixin:
    """Cohesive DetailJsonCapture behavior; no instance state of its own."""

    def _l10c_probe(self, operation, check_cancel=None):
        self._cancel(check_cancel)
        try:
            value = operation()
        except JsonSafetyError:
            self._cancel(check_cancel)
            raise
        except Exception:
            value = None
        self._cancel(check_cancel)
        if self._bound is not None:
            self._verify_binding()
        if self._component_invalid:
            raise JsonSafetyError('Observed submitted component lifetime changed')
        return value
    def _l10c_state(self, state):
        if (not isinstance(state, dict) or set(state) - {'why'} != {'available', 'changed', 'complete'}
                or any(type(state[key]) is not bool for key in ('available', 'changed', 'complete'))
                or ('why' in state and type(state['why']) is not str)):
            self._l10c_unavailable = True
            self._l10c_state_reason = 'malformed'
            return None
        if state['changed']:
            raise JsonSafetyError('Observed corporate L10-C child history changed')
        if not state['available']:
            self._l10c_unavailable = True
            self._l10c_state_reason = 'unavailable'
            self._l10c_unavailable_why = state.get('why', '')
        return state
    def bind_l10c_structure(self, form, grid, table, tab, panel, *, phase, check_cancel=None):
        """C-owned disabled controls and child nodes; never adopt a remount."""
        if phase not in ('start', 'end'):
            raise ValueError('Unknown L10-C structural boundary')
        self._l10c_requested = True
        if (self.observe_component_lifetime(check_cancel=check_cancel) is None
                or self._l10c_history is None or self._l10c_unavailable):
            self._l10c_bind_reason = 'lifetime_or_history'
            return False
        handles = {}
        try:
            for key, locator in (('form', form), ('grid', grid), ('table', table), ('tab', tab), ('panel', panel)):
                def retain():
                    handles[key] = locator.element_handle()
                    return handles[key]
                if self._l10c_probe(retain, check_cancel) is None:
                    self._l10c_unavailable = True
                    self._l10c_bind_reason = 'handle_' + key
                    return False
            probe_result = self._l10c_probe(lambda: self._l10c_history.evaluate(
                '(h,args) => h.bind(args)', {**handles, 'phase': phase}), check_cancel)
            if probe_result is None:
                # A failed evaluation must keep the history permanently
                # unavailable, exactly as _l10c_state(None) did before, so a
                # later lifetime sample can never resurrect it.
                self._l10c_unavailable = True
                self._l10c_bind_reason = 'state_' + phase + '_eval'
                return False
            self._l10c_state_reason = None
            self._l10c_unavailable_why = ''
            state = self._l10c_state(probe_result)
            result = bool(state is not None and not self._l10c_unavailable
                          and (phase == 'start' or state['complete']))
            if not result:
                if state is None:
                    self._l10c_bind_reason = ('state_' + phase + '_'
                                              + (self._l10c_state_reason or 'malformed'))
                elif self._l10c_unavailable:
                    self._l10c_bind_reason = ('state_' + phase + '_'
                                              + (self._l10c_state_reason or 'unavailable')
                                              + ('_' + self._l10c_unavailable_why
                                                 if self._l10c_unavailable_why else ''))
                else:
                    self._l10c_bind_reason = 'state_' + phase + '_incomplete'
            return result
        finally:
            for handle in reversed(list(handles.values())):
                if handle is not None:
                    try:
                        handle.dispose()
                    except Exception:  # nosec B110 - Cleanup preserves Stop and safety failure.
                        pass
    def observe_l10c_lifetime(self, *, check_cancel=None, _final=False):
        """Final=True is the last browser RPC; no later parent/sibling probe."""
        self._cancel(check_cancel)
        self._l10c_requested = True
        if not _final and self.observe_component_lifetime(check_cancel=check_cancel) is None:
            return None
        if self._l10c_history is None:
            return None
        sample = self._l10c_probe(lambda: self._l10c_history.evaluate(
            _L10C_FINAL_SAMPLE if _final else '(h) => h.sample()'), check_cancel)
        if _final:
            self._l10c_clock_end = None
            state = None
            if isinstance(sample, dict):
                self._l10c_state(sample.get('state'))  # Known changes dominate malformed-wrapper fallback.
            if isinstance(sample, dict) and set(sample) == {'state', 'clock'}:
                state, clock = sample['state'], sample['clock']
                if isinstance(clock, dict) and set(clock) == {'epoch_ms', 'timezone'}:
                    try:
                        _capture_clock_interval({'attempt': self.attempt,
                            'start_ms': self._clock_start['epoch_ms'] if self._clock_start else clock['epoch_ms'],
                            'end_ms': clock['epoch_ms'], 'timezone': clock['timezone']}, self.attempt)
                        self._l10c_clock_end = dict(clock)
                    except JsonSafetyError:
                        pass  # An unavailable/reversed final clock grants no dated catalog selection.
        else:
            state = sample
        state = self._l10c_state(state)
        if (state is None or self._l10c_unavailable or not state['complete']):
            return None
        self._l10c_offered = True
        return _capture_l10c_lifetime({'kind': 'corporate-l10c-spa-v1', 'attempt': self.attempt,
            'record_id': self.record_id, 'source_url': self.source_url, 'detail_url': self._bound_url,
            **dict.fromkeys(('fresh_root', 'fresh_form', 'stable_root', 'stable_form',
                             'stable_grid', 'stable_controls', 'enabled_boundaries'), True)},
            attempt=self.attempt, record_id=self.record_id,
            source_url=self.source_url, detail_url=self._bound_url)
    def bind_l10d_structure(self, form, tab, panel, *, phase, check_cancel=None):
        """D-specific boundaries only, never a final sequential end sampler."""
        def cancel():
            self._cancel(check_cancel)
        cancel()
        if phase not in ('start', 'end'):
            raise ValueError('Unknown L10-D structural boundary')
        self._l10d_history.requested = True
        if self.observe_component_lifetime(check_cancel=check_cancel) is None:
            return False
        bound = self._l10d_history.bind(form, tab, panel, phase=phase, cancel=cancel)
        self._verify_binding()
        return bound and self.observe_component_lifetime(check_cancel=check_cancel) is not None

class _ReferenceProvidersMixin:
    """Cohesive DetailJsonCapture behavior; no instance state of its own."""

    def observe_corporate_reference_providers(self, *, check_cancel=None):
        """Optional once-only loaded-source proof; never fetch a reference catalog."""
        from coretax_browser import CaptureCancelled
        from coretax_build_pins import load_build_pins
        from coretax_masa_observer import _PPN_MAIN_BUILD_HASH, _REFERENCE_ORDER_BUILD_HASH

        self._cancel(check_cancel)
        self._verify_binding()
        if self._result is not None:
            sealed = self._result.get('corporate_reference_providers')
            return dict(sealed['builds']) if sealed is not None else None
        if not self._corporate:
            return None
        if self.observe_component_lifetime(check_cancel=check_cancel) is None:
            return None
        if self._reference_providers_attempted:
            return (dict(self._reference_providers['builds'])
                    if self._reference_providers is not None else None)
        self._reference_providers_attempted = True
        configured = load_build_pins()
        sources = _current_corporate_reference_sources()
        pins = {url: configured.get(url) for url in sources}
        if not _corporate_reference_builds(pins):
            return None
        try:
            # This is the existing L11-A script-provider predicate, not cache or
            # Angular inspection. The existing bounded readers own all hashing.
            loaded = self._bound.evaluate('''urls => urls.every(url =>
                [...document.scripts].some(s => s.src === url) ||
                performance.getEntriesByType('resource').some(e => e.name === url && e.initiatorType === 'script'))''',
                list(sources))
            self._cancel(check_cancel)
            observed = {}
            if loaded is True:
                for url in sources:
                    reader = _PPN_MAIN_BUILD_HASH if '/main.' in url else _REFERENCE_ORDER_BUILD_HASH
                    observed[url] = self._bound.evaluate(reader, url)
                    self._cancel(check_cancel)
                    if not isinstance(observed[url], str) or observed[url] != pins[url]:
                        break
        except (JsonSafetyError, CaptureCancelled):
            self._cancel(check_cancel)
            raise
        except Exception:
            self._cancel(check_cancel)
            observed = None
        self._cancel(check_cancel)
        if self.observe_component_lifetime(check_cancel=check_cancel) is None:
            return None
        if not _corporate_reference_builds(observed):
            return None
        self._reference_providers = _capture_corporate_reference_providers({
            'kind': 'corporate-reference-providers-v1', 'attempt': self.attempt,
            'record_id': self.record_id, 'source_url': self.source_url,
            'detail_url': self._bound_url, 'builds': observed}, attempt=self.attempt,
            record_id=self.record_id, source_url=self.source_url, detail_url=self._bound_url)
        return dict(observed)
    def acquire_l4_catalogs(self, form, *, check_cancel=None):
        return self._acquire_corporate_catalogs(form, owner='rshshr-citr-l4-form',
            urls=tuple(CORPORATE_L4_REFERENCE_URLS.values()), passive_url=None,
            maximum=L4_CATALOG_MAX_BYTES, timeout_ms=L4_CATALOG_TIMEOUT_MS,
            receipt='l4_acquisition', event='corporate.l4_catalog_acquisition', check_cancel=check_cancel)
    def acquire_l10a_catalogs(self, form, *, original_form, tab, grid, table, columns, check_cancel=None):
        return self._acquire_corporate_catalogs(form, owner='rshshr-citr-l10a-form',
            urls=CORPORATE_L10A_ACQUISITION_URLS, passive_url=CORPORATE_COUNTRY_REFERENCE_URL,
            maximum=L10A_CATALOG_MAX_BYTES, timeout_ms=L10A_CATALOG_TIMEOUT_MS, receipt='l10a_acquisition',
            event='corporate.l10a_catalog_acquisition', check_cancel=check_cancel,
            owned={'original': original_form, 'tab': tab, 'originalGrid': grid,
                   'originalTable': table, 'columns': columns})
    def acquire_induk_rate_catalog(self, form, *, check_cancel=None):
        from coretax_corporate_projection_induk import induk_rate_reviewed
        if not induk_rate_reviewed((self._reference_providers or {}).get('builds')):
            return None
        return self._acquire_corporate_catalogs(form, owner='rshshr-citr-main-form',
            urls=(CORPORATE_INDUK_REFERENCE_URLS['CIT_TAX_RATE'],), passive_url=None,
            maximum=INDUK_RATE_CATALOG_MAX_BYTES, timeout_ms=5000,
            receipt='induk_rate_acquisition', event='corporate.induk_rate_acquisition',
            check_cancel=check_cancel)
    def l10a_catalog_attempts(self):
        return frozenset(self._l10a_dispatch_boundaries)

class _CorporateCatalogMixin:
    """Cohesive DetailJsonCapture behavior; no instance state of its own."""

    def _acquire_corporate_catalogs(self, form, *, owner, urls, passive_url, maximum,
                                    timeout_ms, receipt, event, check_cancel, owned=None):
        """Return acquired sequences, an empty passive set, or None on refusal.

        The host polls Stop and a monotonic budget independently of the renderer
        timer. A stalled driver RPC can exceed that budget; it is not a hard
        wall-clock deadline or an instantaneous Stop guarantee.
        """
        self._cancel(check_cancel)
        self._verify_binding()
        if (self._result is not None or receipt in self._catalog_acquisition_attempts or self._reasons
                or self._reference_providers is None
                or form.page is not self._bound
                or getattr(self.context, '_spt_financial_route_policy', None) != 'service_workers_blocked'
                or self.observe_component_lifetime(check_cancel=check_cancel) is None):
            return None
        observations = _scoped_observations(self)
        observed = [item for item in observations if item['url'] in urls]
        missing = [url for url in urls if not any(item['url'] == url for item in observed)]
        if (self._seen + len(missing) > self._limits['responses']
                or any(item['status'] not in (None, 200) for item in observed)):
            return None
        if not missing:
            return {}
        country_sequence = None
        if passive_url is not None:
            # A response event only proves the headers. Retain the finished passive
            # packet using the normal reader before it can authorize a GET.
            passive = next(((request, entry) for request, entry in self._requests.items()
                if entry['url'] == passive_url and entry['method'] == 'GET' and entry['request_json'] is None
                and entry.get('status') == 200 and entry['state'] == 'finished'), None)
            if passive is None:
                return None
            request, entry = passive
            try:
                self._process(entry, time.monotonic() + self._limits['drain_seconds'], check_cancel)
            finally:
                self._requests.pop(request, None)
            country_sequence = entry['sequence']
            if (passive_url, country_sequence) not in self._l10a_successful_envelopes or self._reasons:
                return None
            # Reading the passive body can pump a naturally issued catalog GET.
            observations = _scoped_observations(self)
            observed = [item for item in observations if item['url'] in urls]
            missing = [url for url in missing if not any(item['url'] == url for item in observed)]
            if (self._seen + len(missing) > self._limits['responses']
                    or any(item['status'] not in (None, 200) for item in observed)):
                return None
            if not missing:
                return {}
        self._cancel(check_cancel)
        self._verify_binding()
        self._catalog_acquisition_attempts.add(receipt)
        before = self._seen
        boundaries = (self._induk_rate_dispatch_boundaries if receipt == 'induk_rate_acquisition'
                      else self._l4_dispatch_boundaries if owned is None else self._l10a_dispatch_boundaries)
        boundaries.update(dict.fromkeys(missing, before))
        diagnostics.record(event, count=len(missing))
        # Keep the network promise in an owned renderer task so Stop and the
        # host budget can be checked without waiting for the entire fetch.
        deadline = time.monotonic() + timeout_ms / 1000
        task, completed, not_dispatched = None, False, False
        try:
            try:
                task = form.evaluate_handle('''(form, {owner, owned, urls, route, timeout, maximum}) => {
              if (form.localName !== owner || !form.isConnected ||
                  form.ownerDocument !== document || !form.getClientRects().length ||
                  getComputedStyle(form).visibility !== 'visible' ||
                  location.href !== route || urls.some(url => new URL(url).origin !== location.origin))
                return {result:'not-dispatched', stop:()=>{}};
              if (owner === 'rshshr-citr-main-form') {
                const nodes = [...form.querySelectorAll('p-dropdown,ui-dropdown')].filter(e =>
                    e.id === 'TaxRate' || e.getAttribute('name') === 'TaxRate');
                const node = nodes[0];
                if (document.querySelectorAll('rshshr-citr-main-form').length !== 1 ||
                    nodes.length !== 1 || node.localName !== 'p-dropdown' ||
                    node.closest('rshshr-citr-main-form') !== form || node.closest('ui-dropdown') ||
                    node.id !== 'TaxRate' || node.getAttribute('name') !== 'TaxRate' ||
                    !node.getClientRects().length || getComputedStyle(node).visibility !== 'visible' ||
                    node.getAttribute('optionlabel') !== 'CodeDescription' ||
                    node.getAttribute('optionvalue') !== 'Code')
                  return {result:'not-dispatched', stop:()=>{}};
              }
              if (owned !== null) {
                const {original, tab, originalGrid, originalTable, columns} = owned;
                const view = form.closest('.p-tabview'), panel = form.closest('.p-tabview-panel');
                const li = tab.closest('li'), id = tab.getAttribute('aria-controls');
                const href = tab.getAttribute('href');
                const grid = form.querySelectorAll('rshshr-citr-l10a-form-grid1');
                const tables = form.querySelectorAll('table');
                if (form !== original || !tab.isConnected || !view || !panel || !id || panel.id !== id ||
                    tab.closest('.p-tabview') !== view || !li || li.classList.contains('p-disabled') ||
                    tab.getAttribute('aria-disabled') === 'true' || tab.textContent.trim() !== 'L10-A' ||
                    [...view.querySelectorAll('[id]')].filter(node => node.id === id).length !== 1 ||
                    ![null, '', '#', '#' + id].includes(href) ||
                    grid.length !== 1 || grid[0] !== originalGrid ||
                    tables.length !== 1 || tables[0] !== originalTable ||
                    !grid[0].querySelector('ui-grid p-table')?.contains(tables[0]) ||
                    ![...tables[0].tBodies].some(body => [...body.rows].some(row =>
                      !row.classList.contains('p-datatable-emptymessage') && row.getClientRects().length > 0 &&
                      row.cells.length === columns && [...row.cells].every(cell => cell.colSpan === 1 && cell.rowSpan === 1))))
                  return {result:'not-dispatched', stop:()=>{}};
              }
              const controller = new AbortController();
              const state = {result:null, stop:()=>finish(false)};
              const finish = result => {
                if (state.result !== null) return;
                state.result = result;
                clearTimeout(timer);
                controller.abort();
              };
              const timer = setTimeout(()=>finish(false), timeout);
              Promise.all(urls.map(async url => {
                  const response = await fetch(url, {method:'GET', credentials:'same-origin',
                    redirect:'error', cache:'no-store', signal:controller.signal});
                  const mime = (response.headers.get('content-type') || '').split(';')[0].trim().toLowerCase();
                  if (response.status !== 200 || response.url !== url || !response.body ||
                      !(mime === 'application/json' || mime.endsWith('+json'))) return false;
                  const reader = response.body.getReader();
                  let bytes = 0;
                  while (true) {
                    const {value, done} = await reader.read();
                    if (done) return true;
                    bytes += value.byteLength;
                    if (bytes > maximum) { controller.abort(); return false; }
                  }
              })).then(done=>finish(done.every(Boolean) && form.isConnected &&
                form.ownerDocument === document && location.href === route), ()=>finish(false));
              return state;
            }''', {'owner': owner, 'owned': owned, 'urls': missing, 'route': self._bound_url,
                       'timeout': timeout_ms, 'maximum': maximum}, timeout=1000)
            except Exception:
                task = None
            if task is not None:
                while time.monotonic() < deadline:
                    self._cancel(check_cancel)
                    try:
                        result = task.evaluate('state => state.result')
                        if result is not None:
                            not_dispatched = result == 'not-dispatched'
                            completed = result is True and time.monotonic() < deadline
                            break
                        remaining = (deadline - time.monotonic()) * 1000
                        if remaining > 0:
                            self._bound.wait_for_timeout(min(50, remaining))
                    except Exception:
                        break
        finally:
            if task is not None:
                try:
                    task.evaluate('state => state.stop()')
                except Exception:
                    completed = False
                finally:
                    try:
                        task.dispose()
                    except Exception:
                        # Unproved disposal must not authorize acquisition.
                        completed = False
        self._cancel(check_cancel)
        self._verify_binding()
        if not_dispatched:
            for url in missing:
                boundaries.pop(url, None)
        if self.observe_component_lifetime(check_cancel=check_cancel) is None or self._reasons or completed is not True:
            return None
        observations = _scoped_observations(self)
        acquired = {}
        for url in missing:
            matching = [item for item in observations if item['url'] == url]
            if (len(matching) != 1 or matching[0]['sequence'] <= before
                    or matching[0]['status'] != 200 or matching[0]['method'] != 'GET'
                    or matching[0].get('request_json') is not None):
                return None
            acquired[url] = matching[0]['sequence']
        # L4 binds endpoint sequences directly; L10-A also binds its earlier
        # successful country prerequisite without changing the L4 receipt shape.
        fact = (dict(acquired) if country_sequence is None else
                {'country_sequence': country_sequence, 'responses': dict(acquired)})
        self._reference_providers = {**self._reference_providers, receipt: fact}
        return acquired

class _CaptureSealingMixin:
    """Cohesive DetailJsonCapture behavior; no instance state of its own."""

    def _final_lifetimes(self, lifetime, l8_lifetime, l7_lifetime, l10b_lifetime,
                         l10c_lifetime=None, *, check_cancel=None):
        """Only narrow candidates, with every requested history in one last RPC.

        Separate child/parent probes can pump a change to an already sampled
        sibling. This fixed snapshot also closes L7's pre-existing post-sample
        parent-probe window. After it, sealing performs only local checks/I/O.
        """
        self._cancel(check_cancel)
        if not self._component_started or self._component_document is None:
            return None, None, None, None, None
        sample = self._l7_probe(lambda: self._component_document.evaluate(_FINAL_LIFETIMES, {
            'l8': self._l8_history if self._l8_requested else None,
            'l7': self._l7_history if self._l7_requested else None,
            'l10b': self._l10b_history if self._l10b_requested else None,
            'l10c': self._l10c_history if self._l10c_requested else None}), check_cancel)
        self._verify_binding()
        if self._component_invalid:
            raise JsonSafetyError('Observed submitted component lifetime changed')
        sample = sample if isinstance(sample, dict) else {}
        # Check known child changes even when another proof is unavailable or
        # the surrounding reply is malformed; never discard a negative offer
        # just to accept its sibling.
        l7 = self._l7_state(sample.get('l7')) if self._l7_requested else None
        l10b = self._l10b_state(sample.get('l10b')) if self._l10b_requested else None
        l10c = self._l10c_state(sample.get('l10c')) if self._l10c_requested else None
        l8 = sample.get('l8')
        l8_valid = (isinstance(l8, dict) and set(l8) == {
            'initial_clear', 'root_seen', 'root_changed', 'dependent_seen'}
            and all(type(value) is bool for value in l8.values()))
        if self._l8_requested and l8_valid and l8['root_changed']:
            raise JsonSafetyError('Observed corporate L8 root history changed')
        if set(sample) != {'same_document', 'owners', 'l8', 'l7', 'l10b', 'l10c', 'clock'}:
            return None, None, None, None, None
        owners = {'source_owner': False, 'detail_owner': True}
        if (sample['same_document'] is False
                or self._component_observed and sample['owners'] != owners):
            raise JsonSafetyError('Observed submitted component lifetime changed')
        if lifetime is None or sample['same_document'] is not True or sample['owners'] != owners:
            return None, None, None, None, None
        if not l7 or self._l7_unavailable or not l7['available'] or not l7['complete']:
            l7_lifetime = None
        if not l10b or self._l10b_unavailable or not l10b['available'] or not l10b['complete']:
            l10b_lifetime = None
        if not l10c or self._l10c_unavailable or not l10c['available'] or not l10c['complete']:
            l10c_lifetime = None
        if not l8_valid or not l8['initial_clear'] or not l8['root_seen'] or l8['dependent_seen']:
            l8_lifetime = None
        clock = sample['clock']
        if (isinstance(clock, dict) and set(clock) == {'epoch_ms', 'timezone'}
                and type(clock['epoch_ms']) is int and isinstance(clock['timezone'], str)):
            self._final_clock = dict(clock)
        # A final snapshot cannot create a capability that was not offered by
        # its own observer, or repair an unavailable parent/child candidate.
        return lifetime, l8_lifetime, l7_lifetime, l10b_lifetime, l10c_lifetime
    def drain(self, check_cancel=None):
        self._cancel(check_cancel)
        if self._result is not None:
            return json.loads(json.dumps(self._result))
        if not self._binding_intact():
            # Binding lost before finalization (redirect/close/navigation):
            # custody is void, never fatal. The caller falls back to DOM.
            self._mark_binding_lost()
            self._counts['pending'] = len(self._requests)
            self._requests.clear()
            return self._finalize_manifest(check_cancel, clock_end=None,
                                           lifetimes=(None, None, None, None, None))
        deadline = time.monotonic() + self._limits['drain_seconds']
        while self._requests:
            self._cancel(check_cancel)
            if not self._binding_intact():
                self._mark_binding_lost()
                self._counts['pending'] = len(self._requests)
                break
            if time.monotonic() >= deadline:
                self._counts['pending'] = len(self._requests)
                self._reason('response-pending')
                break
            ready = next(((request, entry) for request, entry in self._requests.items()
                          if entry['state'] in ('finished', 'failed')), None)
            if ready is None:
                try:
                    self._bound.wait_for_timeout(100)
                except Exception:
                    # Closed/navigated page during wait: availability loss,
                    # never a driver-text leak. Stop still wins via _cancel.
                    self._cancel(check_cancel)
                    if self._binding_intact():
                        raise
                    self._mark_binding_lost()
                    self._counts['pending'] = len(self._requests)
                    break
                continue
            request, entry = ready
            try:
                if entry['state'] == 'failed':
                    self._counts['failed'] += 1
                else:
                    try:
                        self._process(entry, deadline, check_cancel)
                    except BindingLostError:
                        self._mark_binding_lost()
                        self._counts['pending'] = len(self._requests)
                        self._requests.pop(request, None)
                        break
            finally:
                self._requests.pop(request, None)
            del request, entry, ready
        self._requests.clear()
        self._cancel(check_cancel)
        if not self._binding_intact():
            self._mark_binding_lost()
            return self._finalize_manifest(check_cancel, clock_end=None,
                                           lifetimes=(None, None, None, None, None))
        seen_before_clock = self._seen
        clock_end = self._sample_clock(self._bound, check_cancel)
        try:
            lifetime = self.observe_component_lifetime(check_cancel=check_cancel)
            l8_lifetime = self.observe_l8_lifetime(check_cancel=check_cancel) if self._l8_requested else None
            l7_lifetime = self.observe_l7_lifetime(check_cancel=check_cancel) if self._l7_requested else None
            l10b_lifetime = self.observe_l10b_lifetime(check_cancel=check_cancel) if self._l10b_requested else None
            # Produce every requested child candidate first; the joint snapshot may
            # only narrow it, never create or repair it, and owns the final clock.
            l10c_candidate = (self.observe_l10c_lifetime(check_cancel=check_cancel)
                             if self._l10c_requested else None)
        except BindingLostError:
            self._mark_binding_lost()
            return self._finalize_manifest(check_cancel, clock_end=None,
                                           lifetimes=(None, None, None, None, None))
        try:
            lifetime, l8_lifetime, l7_lifetime, l10b_lifetime, l10c_lifetime = self._final_lifetimes(
                lifetime, l8_lifetime, l7_lifetime, l10b_lifetime, l10c_candidate,
                check_cancel=check_cancel)
        except BindingLostError:
            self._mark_binding_lost()
            return self._finalize_manifest(check_cancel, clock_end=None,
                                           lifetimes=(None, None, None, None, None))
        if self._l10c_requested:
            # The joint snapshot owns the final clock. Only an actually offered
            # C fact needs its own last RPC to re-prove that clock; when C was
            # never offered, the joint turn clock still belongs to this capture
            # and must survive an unavailable C candidate.
            if self._l10c_offered:
                clock_end = None
                if lifetime is not None and self._final_clock is not None:
                    try:
                        l10c_final = self.observe_l10c_lifetime(check_cancel=check_cancel, _final=True)
                    except BindingLostError:
                        self._mark_binding_lost()
                        return self._finalize_manifest(check_cancel, clock_end=None,
                                                       lifetimes=(None, None, None, None, None))
                    if l10c_final is not None:
                        l10c_lifetime = l10c_final
                        clock_end = self._final_clock
                    else:
                        l10c_lifetime = None
                if l10c_lifetime is None:
                    self._reason('corporate-l10c-not-sealed')
            elif self._final_clock is not None:
                # No C fact to seal: the joint snapshot clock is the capture's
                # final clock, not a pre-final sample.
                clock_end = self._final_clock
        self._cancel(check_cancel)
        binding_lost = not self._binding_intact()
        if binding_lost:
            self._mark_binding_lost()
            clock_end = None
            lifetime = l8_lifetime = l7_lifetime = l10b_lifetime = l10c_lifetime = None
        if self._requests or self._seen != seen_before_clock:
            # Evaluating environment metadata pumps browser events too. A late
            # reply may already be excluded by MIME and absent from _requests.
            # It is outside the final drain, never an empty/complete set.
            self._counts['pending'] += len(self._requests)
            self._reason('response-after-final-drain')
            self._requests.clear()
        return self._finalize_manifest(check_cancel, clock_end=clock_end,
                                       lifetimes=(lifetime, l8_lifetime, l7_lifetime,
                                                  l10b_lifetime, l10c_lifetime))

class _CaptureManifestMixin:
    """Cohesive DetailJsonCapture sealing manifest behavior; no instance state."""

    def _reference_providers_for_manifest(self, lifetime):
        if self._reference_providers is None or lifetime is None:
            return None
        providers = deepcopy(self._reference_providers)
        l4_receipt = providers.get('l4_acquisition')
        if l4_receipt and any((url, sequence) not in self._l4_successful_envelopes
                or sum(item['url'] == url for item in self._observations) != 1
                for url, sequence in l4_receipt.items()):
            providers.pop('l4_acquisition')
        receipt = providers.get('l10a_acquisition')
        if receipt and (not _valid_l10a_receipt(receipt, self._responses,
                self._l10a_successful_envelopes, self._bound_url)
                or any(sum(item['url'] == url for item in self._observations) != 1
                       for url in receipt['responses'])):
            providers.pop('l10a_acquisition')
        rate_receipt = providers.get('induk_rate_acquisition')
        if rate_receipt and (not _valid_induk_rate_receipt(rate_receipt, self._responses,
                self._induk_rate_successful_envelopes, self._bound_url)
                or any(sum(item['url'] == url for item in self._observations) != 1
                       for url in rate_receipt)):
            providers.pop('induk_rate_acquisition')
        return providers

    def _finalize_manifest(self, check_cancel, *, clock_end, lifetimes):
        lifetime, l8_lifetime, l7_lifetime, l10b_lifetime, l10c_lifetime = lifetimes
        self._record_unconsumed_masa_seeds()
        result = {'version': 1, 'attempt': self.attempt, 'record_id': self.record_id,
                  'scope': list(self.scope), 'source_url': self.source_url, 'detail_url': self._bound_url,
                  'limits': dict(self._limits), 'counts': dict(self._counts),
                  'complete': not self._reasons, 'reasons': list(self._reasons),
                  'responses': list(self._responses), 'credentials_accessed': False}
        for key, value in (
                ('component_lifetime', lifetime),
                ('corporate_l8_lifetime', l8_lifetime),
                ('corporate_l7_lifetime', l7_lifetime if lifetime is not None else None),
                ('corporate_l10b_lifetime', l10b_lifetime if lifetime is not None else None),
                ('corporate_l10c_lifetime', l10c_lifetime if lifetime is not None else None)):
            if value is not None:
                result[key] = value
        self._attach_masa_direct_summary(result)
        if self._clock_start is not None and clock_end is not None:
            try:
                result['clock_interval'] = _capture_clock_interval({
                    'attempt': self.attempt, 'start_ms': self._clock_start['epoch_ms'],
                    'end_ms': clock_end['epoch_ms'], 'timezone': clock_end['timezone']}, self.attempt)
            except JsonSafetyError:
                pass  # An unavailable/reversed sample cannot authorize dated selection.
        if 'clock_interval' in result:
            providers = self._reference_providers_for_manifest(lifetime)
            if providers is not None:
                result['corporate_reference_providers'] = providers
        raw = json.dumps(result, ensure_ascii=False, sort_keys=True).encode('utf-8')
        manifest = self._write('manifest.json', raw, check_cancel)
        self._cancel(check_cancel)
        self._manifest_hash = hashlib.sha256(raw).hexdigest()
        self._result = {**result, 'manifest': manifest, 'manifest_sha256': self._manifest_hash}
        return json.loads(json.dumps(self._result))

class _RequestEventsMixin:
    """Cohesive DetailJsonCapture behavior; no instance state of its own."""

    def _candidate(self, target, frame):
        return (target.context is self.context and frame is target.main_frame
                and frame.parent_frame is None
                and (target is self.page or target.opener() is self.page))
    def _on_request(self, request):
        if not self._active or self._result is not None:
            return
        try:
            # Replacement changes L1-D input despite ordinary capture excluding
            # this prefix. Retain only a value-free veto; never inspect its body.
            if (self._component_listener is not None and request.method == 'POST'
                    and request.url == ORIGIN + '/returnsheet/api/returnsheetsfinancialstatements'
                    and request.frame is self.page.main_frame):
                self._component_invalid = True
            reference = (request.url in self._reference_urls
                         and request.method == 'GET' and request.post_data is None)
            if (not _safe_url(request.url) or request.resource_type not in ('xhr', 'fetch')
                    or not (urlparse(request.url).path.startswith('/returnsheet/api/') or reference)
                    or urlparse(request.url).path.casefold().startswith('/returnsheet/api/returnsheets')):
                return
            frame = request.frame
            target = frame.page
            if (not self._candidate(target, frame) or not self._detail_matches(frame.url)
                    or self._bound is not None and target is not self._bound):
                return
            if self._seen >= self._limits['responses']:
                self._reason('response-limit')
                return
            self._seen += 1
            post = request.post_data
            request_json = None
            if post is not None:
                if not isinstance(post, str) or len(post.encode('utf-8')) > MAX_REQUEST_METADATA_BYTES:
                    self._reason('request-context-limit')
                    return
                request_json = _json(post)
                if _has_secret(request_json):
                    self._reason('secret-request')
                    return
                request_json = _freeze_observation_value(request_json)
            # Catatan observasi menyimpan metadata request terbatas, termasuk
            # request_json, tanpa menahan objek request/response driver atau
            # byte body respons pada catatan ini.
            observation = {'target': target, 'frame_url': frame.url, 'url': request.url,
                           'method': request.method, 'request_json': request_json,
                           'sequence': self._seen, 'status': None}
            direct_dispatch = self._record_masa_direct_sequence(request.url, self._seen)
            self._observations.append(observation)
            self._requests[request] = {**observation, 'frame': frame,
                                       'observation': observation,
                                       'state': 'pending', 'response': None,
                                       'masa_direct': direct_dispatch}
        except Exception:
            # Driver/JSON exception text may contain credentials; never persist it.
            self._reason('request-context-unavailable')

    def _record_masa_direct_sequence(self, url, sequence):
        direct_dispatch = getattr(self, '_masa_dispatch_active', 0) > 0
        direct_sequences = getattr(self, '_masa_direct_sequences', None)
        if direct_dispatch and direct_sequences is not None:
            direct_sequences.setdefault(url, set()).add(sequence)
        return direct_dispatch

    def _on_response(self, response):
        entry = self._requests.get(response.request)
        if entry is None:
            return
        try:
            if response.url != entry['url'] or not _safe_url(response.url):
                entry['state'] = 'failed'
                self._reason('response-source-mismatch')
                return
            # Authorization failure is decisive even when the server sends HTML.
            # Keep only the status: no rejected body is read or persisted.
            entry['status'] = response.status
            entry['observation']['status'] = entry['status']
            if entry['status'] in (401, 403):
                entry['state'] = 'failed'
                self._reason('authorization-rejected')
                return
            content_type = response.header_value('content-type') or ''
            mime = content_type.split(';', 1)[0].strip().casefold()
            if mime != 'application/json' and not mime.endswith('+json'):
                self._requests.pop(response.request)
                self._counts['excluded'] += 1
                return
            entry.update(response=response, content_type=mime,
                         content_length=response.header_value('content-length'), status=response.status)
        except Exception:
            entry['state'] = 'failed'
            self._reason('response-metadata-unavailable')
    def _on_finished(self, request):
        entry = self._requests.get(request)
        if entry is not None and entry['state'] != 'failed':
            entry['state'] = 'finished'
    @staticmethod
    def _failed_endpoint_role(url):
        if url == UNIFIKASI_REFERENCE_URL or url in PPH21_REFERENCE_URLS:
            return 'masa_reference'
        if url in CORPORATE_REFERENCE_REQUESTS:
            return 'corporate_reference'
        if url.startswith(ORIGIN + '/returnsheet/api/loadcit/'):
            return 'corporate_load'
        roles = {
            ORIGIN + '/returnsheet/api/prefillreturnsheet/corporate-income': 'corporate_primary',
            CORPORATE_TIN_LOOKUP_URL: 'corporate_tin_lookup',
            ORIGIN + '/returnsheet/api/prefillreturnsheet/withholding-tax': 'unifikasi_primary',
            ORIGIN + '/returnsheet/api/prefillreturnsheet/nvat': 'ppn_primary',
            ORIGIN + '/returnsheet/api/loadndvat/lc-grid/footer': 'ppn_lc_footer',
            ORIGIN + '/returnsheet/api/prefillreturnsheet/article-2126': 'pph21_primary',
            ORIGIN + '/returnsheet/api/loadarticle2126/branchid-summary-grid': 'pph21_branch_summary',
        }
        roles.update({
            ORIGIN + '/returnsheet/api/loadwtr/' + name + '-grid': 'unifikasi_' + name.replace('-', '_')
            for name in ('list-i-bpu', 'list-i-bpnr', 'list-ii-sp', 'list-ii-cy', 'attachment-i')
        })
        roles.update({
            ORIGIN + '/returnsheet/api/loadndvat/' + name + '-grid': 'ppn_' + name
            for name in ('la1', 'la2', 'lb1', 'lb2', 'lb3', 'lc')
        })
        return roles.get(url, 'other')
    def _on_failed(self, request):
        entry = self._requests.get(request)
        if entry is not None:
            entry['state'] = 'failed'
            # One initial natural Masa grid seed may quarantine only itself.
            # The observer re-enters the tab for one fresh natural seed, then
            # direct acquisition resumes from that verified replacement. No
            # synthetic retry is created here; every other failure is poison.
            endpoint = entry['url']
            is_masa_grid = (
                getattr(self, 'masa_api_first', False)
                and entry.get('method') == 'POST'
                and (getattr(self, '_masa_tax', None), endpoint) in _masa_grid_roles()
            )
            quarantined = False
            if is_masa_grid:
                body = entry.get('request_json')
                failed = self._masa_failed_seeds.get(endpoint)
                sequence = entry.get('sequence')
                prior_natural = any(
                    item.get('target') is entry.get('target')
                    and item.get('url') == endpoint
                    and type(item.get('sequence')) is int
                    and item['sequence'] < sequence
                    for item in self._observations
                )
                direct_sequences = getattr(self, '_masa_direct_sequences', {}).get(endpoint, set())
                direct_request = entry.get('masa_direct') or sequence in direct_sequences
                quarantined = (
                    not self._reasons
                    and self._result is None
                    and entry.get('status') not in (401, 403)
                    and not getattr(self, '_masa_dispatch_active', 0)
                    and not direct_request
                    and not prior_natural
                    and endpoint not in self._masa_seed_reacquire_attempted
                    and endpoint not in self._masa_consumed_seeds
                    and endpoint not in getattr(self, '_masa_completed_endpoints', set())
                    and not failed
                    and isinstance(body, dict)
                    and body.get('ReturnSheetRecordId') == self.record_id
                )
                if quarantined:
                    self._masa_failed_seeds.setdefault(endpoint, set()).add(sequence)
                elif entry.get('status') in (401, 403):
                    self._reason('authorization-rejected')
                else:
                    self._reason('request-failed')
            else:
                self._reason('request-failed')
            diagnostics.record('json.request_failed', level='WARNING',
                               failed_endpoint_role=self._failed_endpoint_role(endpoint))

def _packet_context(descriptor, *, clock, lifetime, providers, l8_lifetime,
                    l7_lifetime, l10b_lifetime, l10c_lifetime, l10d_lifetime):
    context = dict(descriptor)
    if clock is not None:
        context['clock_interval'] = dict(clock)
    if lifetime is not None:
        context['component_lifetime'] = dict(lifetime)
    if providers is not None:
        context['corporate_reference_providers'] = deepcopy(providers)
    for key, value in (
        ('corporate_l8_lifetime', l8_lifetime),
        ('corporate_l7_lifetime', l7_lifetime),
        ('corporate_l10b_lifetime', l10b_lifetime),
        ('corporate_l10c_lifetime', l10c_lifetime),
        ('corporate_l10d_lifetime', l10d_lifetime),
    ):
        if value is not None:
            context[key] = dict(value)
    return context


class _CaptureCustodyMixin:
    """Cohesive DetailJsonCapture behavior; no instance state of its own."""

    def _read_response_body(self, response, declared, maximum, deadline, check_cancel):
        if declared is not None and (not re.fullmatch(r'[0-9]+', declared)
                                     or int(declared) > maximum):
            self._reason('body-size-limit')
            return None
        if declared is not None and int(declared) + self._read_bytes > self._limits['attempt_bytes']:
            self._reason('attempt-byte-limit')
            return None
        # Driver membaca seluruh body sekaligus; batas byte/waktu diperiksa lagi
        # sesudahnya, sehingga batas ini bukan jaminan RAM atau interupsi seketika.
        try:
            raw = response.body()
        except Exception:
            # The adapter may raise outside Playwright's error types. Record only the fixed reason.
            self._reason('body-read-failed')
            return None
        self._cancel(check_cancel)
        self._verify_binding()
        if time.monotonic() >= deadline:
            self._reason('drain-deadline')
            return None
        if not isinstance(raw, bytes) or len(raw) > maximum:
            self._reason('body-size-limit')
            return None
        self._read_bytes += len(raw)
        if self._read_bytes > self._limits['attempt_bytes']:
            self._reason('attempt-byte-limit')
            return None
        return raw

    def iter_bodies(self, check_cancel=None):
        self._cancel(check_cancel)
        if self._result is None:
            raise JsonSafetyError('Capture must be drained before resolving body references')
        # Binding-lost (and every other incompleteness) still resolves held
        # bytes below for custody/hash/privacy and negative identity checks.
        # Native eligibility stays false because manifest['complete'] is
        # False; resolving refused bodies never grants projection.
        try:
            self._hold(self.folder / self._relative)
            with locked_file(self.folder / self._result['manifest']) as stream:
                manifest = stream.read()
            if hashlib.sha256(manifest).hexdigest() != self._manifest_hash:
                raise JsonSafetyError('Private capture manifest changed')
            saved = _json(manifest)
            if saved['attempt'] != self.attempt or saved['scope'] != self.scope or saved['record_id'] != self.record_id:
                raise JsonSafetyError('Private capture scope or attempt changed')
            clock = (_capture_clock_interval(saved['clock_interval'], self.attempt)
                     if 'clock_interval' in saved else None)
            lifetime = (_capture_component_lifetime(saved['component_lifetime'], attempt=self.attempt,
                record_id=self.record_id, source_url=self.source_url, detail_url=self._bound_url)
                if 'component_lifetime' in saved else None)
            providers = (_capture_corporate_reference_providers(saved['corporate_reference_providers'],
                attempt=self.attempt, record_id=self.record_id,
                source_url=self.source_url, detail_url=self._bound_url)
                if 'corporate_reference_providers' in saved else None)
            if providers is not None and (lifetime is None or clock is None):
                raise JsonSafetyError('Private reference providers lack original lifetime or clock')
            l8_lifetime = (_capture_l8_lifetime(saved['corporate_l8_lifetime'], attempt=self.attempt,
                record_id=self.record_id, source_url=self.source_url, detail_url=self._bound_url)
                if 'corporate_l8_lifetime' in saved else None)
            l7_lifetime = (_capture_l7_lifetime(saved['corporate_l7_lifetime'], attempt=self.attempt,
                record_id=self.record_id, source_url=self.source_url, detail_url=self._bound_url)
                if 'corporate_l7_lifetime' in saved else None)
            l10b_lifetime = (_capture_l10b_lifetime(saved['corporate_l10b_lifetime'], attempt=self.attempt,
                record_id=self.record_id, source_url=self.source_url, detail_url=self._bound_url)
                if 'corporate_l10b_lifetime' in saved else None)
            if l10b_lifetime is not None and lifetime is None:
                raise JsonSafetyError('Private L10-B history lacks its component lifetime')
            l10c_lifetime = (_capture_l10c_lifetime(saved['corporate_l10c_lifetime'], attempt=self.attempt,
                record_id=self.record_id, source_url=self.source_url, detail_url=self._bound_url)
                if 'corporate_l10c_lifetime' in saved else None)
            if l7_lifetime is not None and lifetime is None:
                raise JsonSafetyError('Private L7 history lacks its component lifetime')
            if l10c_lifetime is not None and lifetime is None:
                raise JsonSafetyError('Private L10-C history lacks its component lifetime')
            if l8_lifetime is not None and lifetime is None:
                raise JsonSafetyError('Private L8 history lacks its component lifetime')
            from coretax_corporate_l10d import validate_lifetime
            l10d_lifetime = (validate_lifetime(saved['corporate_l10d_lifetime'], lifetime)
                if 'corporate_l10d_lifetime' in saved else None)
            for descriptor in saved['responses']:
                self._cancel(check_cancel)
                relative = Path(descriptor['relative_path'])
                if (relative.is_absolute() or '..' in relative.parts or relative.parent != self._relative
                        or descriptor['attempt'] != self.attempt or 'clock_interval' in descriptor
                        or 'component_lifetime' in descriptor or 'corporate_l8_lifetime' in descriptor
                        or 'corporate_l7_lifetime' in descriptor or 'corporate_reference_providers' in descriptor or 'corporate_l10b_lifetime' in descriptor or 'corporate_l10c_lifetime' in descriptor or 'corporate_l10d_lifetime' in descriptor):
                    raise JsonSafetyError('Unsafe private response reference')
                self._hold(self.folder / self._relative)
                with locked_file(self.folder / relative) as stream:
                    raw = stream.read(self._limits['body_bytes'] + 1)
                if (len(raw) != descriptor['bytes'] or len(raw) > self._limits['body_bytes']
                        or hashlib.sha256(raw).hexdigest() != descriptor['sha256']):
                    raise JsonSafetyError('Private response bytes changed')
                self._cancel(check_cancel)
                payload = _json(raw)
                if _has_secret(payload):
                    raise JsonSafetyError('Private response no longer meets privacy policy')
                self._cancel(check_cancel)
                context = _packet_context(
                    descriptor, clock=clock, lifetime=lifetime, providers=providers,
                    l8_lifetime=l8_lifetime, l7_lifetime=l7_lifetime, l10b_lifetime=l10b_lifetime,
                    l10c_lifetime=l10c_lifetime, l10d_lifetime=l10d_lifetime)
                yield {'body': raw, 'payload': payload, 'context': context}
                del raw, payload
        except (OSError, ValueError, KeyError, TypeError):
            raise JsonSafetyError('Private capture references cannot be safely resolved') from None
    def close(self):
        self._active = False
        self._requests.clear()
        self._observations.clear()
        if self._l10b_history is not None:
            try:
                self._l10b_history.evaluate('(h) => h.disconnect()')
            except Exception:  # nosec B110 - Owned cleanup preserves Stop and original failure.
                pass
            try:
                self._l10b_history.dispose()
            except Exception:  # nosec B110 - Owned cleanup preserves Stop and original failure.
                pass
            self._l10b_history = None
        if self._l10c_history is not None:
            try:
                self._l10c_history.evaluate('(h) => h.disconnect()')
            except Exception:  # nosec B110 - Cleanup preserves original outcome.
                pass
            try:
                self._l10c_history.dispose()
            except Exception:  # nosec B110 - Cleanup preserves original outcome.
                pass
            self._l10c_history = None
        self._l10d_history.close()
        if self._l7_history is not None:
            try:
                self._l7_history.evaluate('(h) => h.disconnect()')
            except Exception:  # nosec B110 - Owned cleanup must preserve the original outcome.
                pass
            try:
                self._l7_history.dispose()
            except Exception:  # nosec B110 - Owned cleanup must preserve the original outcome.
                pass
            self._l7_history = None
        if self._l8_history is not None:
            try:
                self._l8_history.evaluate('(h) => h.disconnect()')
            except Exception:  # nosec B110 - Owned cleanup is best effort; preserve the original outcome.
                pass
            try:
                self._l8_history.dispose()
            except Exception:  # nosec B110 - Owned cleanup is best effort; preserve the original outcome.
                pass
            self._l8_history = None
        if self._component_listener is not None:
            try:
                self.page.remove_listener('framenavigated', self._component_listener)
            except Exception:  # nosec B110 - Owned cleanup is best effort; preserve the original outcome.
                pass
            self._component_listener = None
        if self._component_document is not None:
            try:
                self._component_document.dispose()
            except Exception:  # nosec B110 - Owned cleanup is best effort; preserve the original outcome.
                pass
            self._component_document = None
        if self._masa_document is not None:
            from coretax_portal_request import dispose_owned_document
            dispose_owned_document(self._masa_document)
            self._masa_document = None
        for event, callback in reversed(self._listeners):
            try:
                self.context.remove_listener(event, callback)
            except Exception:  # nosec B110 - Owned cleanup is best effort; preserve the original outcome.
                pass  # Context may already be disposed; never close user pages.
        self._listeners.clear()
        self._guard.close()

class _L9GroupMixin:
    """Cohesive DetailJsonCapture behavior; no instance state of its own."""

    def acquire_l9_group(self, table, record, endpoint, group, selector, index, max_pages,
                         check_cancel, deadline):
        """Reset the read query, not global paginator storage; use original custody."""
        from coretax_corporate_projection_l9 import L9_GRIDS
        from coretax_json import _UnsupportedMetadata
        from coretax_l3b_native import _payload, _reviewed_url
        from coretax_l9_pagination import valid_query, page_shape
        from coretax_portal_request import CORETAX_BROWSER_REQUEST, CORETAX_SESSION_PREFIX

        label = f"L9/{endpoint.rsplit('/', 1)[-1]}/{group}"
        ordinal = next((i+1 for i, pair in enumerate(L9_GRIDS) if pair == (label, endpoint)), None)
        gate, pages, total, owner = 'session', 0, None, None
        complete = False
        started = time.monotonic()
        self._cancel(check_cancel)
        try:
            self._verify_binding()
            scope = _reviewed_url(record)
            if (not self.l3b_api_first or self._result is not None or self._reasons
                    or scope is None or scope[0] != self._bound_url or record['record_id'] != self.record_id
                    or table.page is not self._bound
                    or getattr(self.context, '_spt_financial_route_policy', None) != 'service_workers_blocked'
                    or ordinal is None
                    or self.observe_component_lifetime(check_cancel=check_cancel) is None):
                return None
            gate = 'owner'
            owner = table.element_handle(timeout=1000)
            if owner is None:
                return None
            guard = """(doc, spec) => {
                const t=spec.table, grid=t?.closest(spec.selector), form=grid?.closest('rshshr-citr-l9-form');
                const all=form?.querySelectorAll(spec.selector);
                return !!(doc===document && location.href===spec.route && t?.isConnected && form &&
                    all?.[spec.index]===grid && grid.querySelectorAll('p-table').length===1 &&
                    grid.querySelector('p-table')===t && t.querySelectorAll('table').length===1 &&
                    t.getClientRects().length && navigator.language==='id-ID' &&
                    Intl.DateTimeFormat().resolvedOptions().timeZone==='Asia/Jakarta');
            }"""
            spec = {'table': owner, 'selector': selector, 'index': index, 'route': self._bound_url}

            def bound():
                self._cancel(check_cancel)
                self._verify_binding()
                if self._reasons or time.monotonic() >= deadline:
                    return False
                ok = self._component_document.evaluate(guard, spec)
                self._cancel(check_cancel)
                self._verify_binding()
                return ok is True and not self._reasons and time.monotonic() < deadline

            if not bound():
                return None
            gate = 'initial_query'
            observations = [item for item in _scoped_observations(self)
                            if item['url'] == endpoint and isinstance(item['request_json'], dict)
                            and item['request_json'].get('GroupType') == group]
            if len(observations) != 1:
                return None
            initial = observations[0]
            query = initial['request_json']
            if query.get('ReturnSheetRecordId') != self.record_id:
                raise JsonSafetyError('Observed L9 group belongs to a different selected return')
            if (not valid_query(query, self.record_id, group) or initial['method'] != 'POST'
                    or initial['frame_url'] != self._bound_url or initial['status'] not in (None, 200)):
                return None

            def take(q, after):
                return self._l3b_take_packet(endpoint, q, 'POST',
                    min(deadline, time.monotonic() + 8), check_cancel, after=after)

            gate = 'initial_packet'
            raw = take(query, initial['sequence'] - 1)
            if raw is None or not bound():
                return None
            total, stale = page_shape(query, _payload(raw))
            # A verified original total is a lower-level custody fact, even
            # if later group acquisition or whole-return projection refuses.
            previous_total = self.l9_verified_totals.setdefault(label, total)
            if previous_total != total:
                raise JsonSafetyError('Corporate L9 group total changed during initialization')
            diagnostics.record('corporate.l9_group_pagination', l9_pagination_gate='initial_verified',
                               table_ordinal=ordinal, page_rows=query['Rows'],
                               l9_pagination_offset=query['First'], total=total)
            gate = 'page_plan'
            js = ('async (doc, spec) => {const same = ' + guard + ';'
                  'if (!same(doc,spec)) return null;'
                  'const reply = await (' + CORETAX_BROWSER_REQUEST + ')(spec);'
                  'return same(doc,spec) ? reply : null;}')

            prepared = _l9_group_prepare_plan(
                self, endpoint, group, query, raw, total, max_pages,
                self.record_id, initial['sequence'], js, spec, bound,
                deadline, check_cancel)
            if prepared is None:
                return None
            first_captured, queries, expected = prepared
            for q in queries:
                if q == first_captured:
                    pages += 1
                    continue
                gate = 'reset_packet' if q['First'] == 0 else 'page_packet'
                if not bound():
                    return None
                before = self._seen
                remaining = int((deadline - time.monotonic()) * 1000)
                if remaining <= 0:
                    return None
                reply = self._component_document.evaluate(js, {**spec, 'origin': ORIGIN,
                    'method': 'POST', 'path': urlparse(endpoint).path, 'body': q,
                    'rawResponse': True, 'tokenPrefix': CORETAX_SESSION_PREFIX,
                    'timeoutMs': min(8000, remaining), 'maxChars': 4 * 1024 * 1024})
                self._cancel(check_cancel)
                if isinstance(reply, dict) and reply.get('status') in (401, 403):
                    self._reason('authorization-rejected')
                    return None
                if (not bound() or not isinstance(reply, dict) or reply.get('status') != 200
                        or not isinstance(reply.get('raw'), str)):
                    return None
                new = take(q, before)
                if new is None:
                    return None
                if new != reply['raw'].encode('utf-8'):
                    raise JsonSafetyError('Direct L9 group response contradicts original bytes')
                if q == query and new != raw:
                    raise JsonSafetyError('Corporate L9 original page changed after group reset')
                _, is_stale = page_shape(q, _payload(new), expected_total=total)
                if is_stale:
                    return None
                pages += 1
            gate = 'final_owner'
            if not bound() or self.observe_component_lifetime(check_cancel=check_cancel) is None or not bound():
                return None
            # No unexplained extra request may enter this group binding.
            actual = [item['request_json'] for item in _scoped_observations(self)
                      if item['url'] == endpoint and isinstance(item['request_json'], dict)
                      and item['request_json'].get('GroupType') == group]
            gate = 'request_inventory'
            if (sorted(json.dumps(q, sort_keys=True) for q in actual)
                    != sorted(json.dumps(q, sort_keys=True) for q in expected)):
                return None
            complete = True
            return {'pages': [{'request_json': q, 'offset': q['First']} for q in queries],
                    'initialization': [{'endpoint': endpoint, 'request_json': query}] if stale else []}
        except _UnsupportedMetadata:
            self._cancel(check_cancel)
            return None
        finally:
            if owner is not None:
                try:
                    owner.dispose()
                except Exception:
                    diagnostics.record('corporate.l9_group_pagination', l9_pagination_gate='cleanup_failed',
                                       level='WARNING')
            diagnostics.record('corporate.l9_group_pagination',
                               l9_pagination_gate='verified' if complete else gate,
                               table_ordinal=ordinal, pages=pages, total=total,
                               duration_ms=(time.monotonic() - started) * 1000)


def _reviewed_grid_roles():
    from coretax_corporate_projection_l11a import _L11A_OWNERS
    from coretax_json import (CORPORATE_L10A_GRID_URL, CORPORATE_L11A_GRID_URLS,
                              CORPORATE_L4_GRID_URL)

    roles = {CORPORATE_L10A_GRID_URL: ('rshshr-citr-l10a-form', 'rshshr-citr-l10a-form-grid1', 1, 1, 'L10-A'),
             CORPORATE_L4_GRID_URL: ('rshshr-citr-l4-form', 'rshshr-citr-l4-grid1', 2, 1, 'L4')}
    roles.update({url: ('rshshr-citr-l11a-form', _L11A_OWNERS[i], 5, i+1, 'L11-A')
        for i, url in zip((0, 1, 2, 4), CORPORATE_L11A_GRID_URLS, strict=True)})
    return roles


def _emit_reviewed_grid_progress(capture, label, pages, page_total):
    report = getattr(capture, 'report_reviewed_grid_progress', None)
    if callable(report):
        report(label, pages, page_total)


def _reviewed_grid_progress_or_stop(capture, check_cancel, deadline, label, pages, planned):
    capture._cancel(check_cancel)
    if time.monotonic() >= deadline:
        return False
    _emit_reviewed_grid_progress(capture, label, pages, planned)
    return True


def _reviewed_grid_reply_ok(capture, reply, bound, check_cancel):
    capture._cancel(check_cancel)
    if isinstance(reply, dict) and reply.get('status') in (401, 403):
        capture._reason('authorization-rejected')
        return False
    return (bound() and isinstance(reply, dict) and reply.get('status') == 200
            and isinstance(reply.get('raw'), str))


def _reviewed_grid_send_page(capture, endpoint, query, total, *, js, spec, bound,
                             deadline, check_cancel, after):
    from coretax_portal_request import CORETAX_SESSION_PREFIX

    if not bound():
        return False
    remaining = int((deadline - time.monotonic()) * 1000)
    if remaining <= 0:
        return False
    reply = capture._component_document.evaluate(js, {**spec, 'origin': ORIGIN,
        'method': 'POST', 'path': urlparse(endpoint).path, 'body': query,
        'rawResponse': True, 'tokenPrefix': CORETAX_SESSION_PREFIX,
        'timeoutMs': min(8000, remaining), 'maxChars': 4 * 1024 * 1024})
    if not _reviewed_grid_reply_ok(capture, reply, bound, check_cancel):
        return False
    packet = capture._l3b_take_packet(endpoint, query, 'POST',
        min(deadline, time.monotonic() + 8), check_cancel, after=after)
    if packet is None:
        return False
    if packet != reply['raw'].encode('utf-8'):
        raise JsonSafetyError('Direct grid response contradicts original bytes')
    _reviewed_grid_page_total(endpoint, query, packet, total)
    return True


def _reviewed_grid_send_plan(capture, endpoint, queries, first_captured, total, *,
                             js, spec, bound, deadline, check_cancel, progress_label):
    pages = 1
    if not _reviewed_grid_progress_or_stop(
            capture, check_cancel, deadline, progress_label, pages, len(queries)):
        return False, pages
    for query in queries:
        if query == first_captured:
            continue  # Retain original seed exactly once, even when it was the last page.
        before = capture._seen
        if not _reviewed_grid_send_page(
                capture, endpoint, query, total, js=js, spec=spec, bound=bound,
                deadline=deadline, check_cancel=check_cancel, after=before):
            return False, pages
        pages += 1
        if not _reviewed_grid_progress_or_stop(
                capture, check_cancel, deadline, progress_label, pages, len(queries)):
            return False, pages
    return True, pages


def _reviewed_grid_page_total(endpoint, q, raw, expected=None):
    from coretax_corporate_projection import _active_grid_payload
    from coretax_json import CORPORATE_L10A_GRID_URL, _UnsupportedMetadata, _corporate_integer
    from coretax_l3b_native import _payload

    payload = _payload(raw)
    if expected is not None:
        declared = _grid_declared_total(payload)
        if declared is not None and declared != expected:
            raise JsonSafetyError('Direct grid source total changed within one query')
    if not _active_grid_payload(payload):
        raise _UnsupportedMetadata('unsupported_direct_grid_payload')
    n = _corporate_integer(payload['TotalRecords'])
    if expected is not None and n != expected:
        raise JsonSafetyError('Direct grid source total changed within one query')
    data = payload['Data']
    if endpoint == CORPORATE_L10A_GRID_URL and n == 0 and data is None:
        data = []
    if (not 0 <= n <= 100000 or not isinstance(data, list)
            or any(not isinstance(row, dict) for row in data)
            or q['First'] >= max(n, 1)
            or len(data) != min(q['Rows'], n-q['First'])):
        raise _UnsupportedMetadata('unsupported_direct_grid_cardinality')
    return n


def _grid_declared_total(payload):
    """Read one valid declared total without judging the rest of the shape."""
    from coretax_json import _corporate_integer
    if not isinstance(payload, dict) or 'TotalRecords' not in payload:
        return None
    try:
        return _corporate_integer(payload['TotalRecords'])
    except JsonSafetyError:
        return None


def _grid_exact_match(left, right):
    if type(left) is dict and type(right) is dict:
        return (left.keys() == right.keys()
                and all(_grid_exact_match(left[key], right[key]) for key in left))
    if type(left) is list and type(right) is list:
        return (len(left) == len(right)
                and all(_grid_exact_match(a, b) for a, b in zip(left, right)))
    return type(left) is type(right) and left == right


def _grid_probe_sequence(capture, endpoint, query, after):
    matches = [item['sequence'] for item in _scoped_observations(capture)
               if item['url'] == endpoint and item['method'] == 'POST'
               and item['request_json'] == query and item['sequence'] > after
               and item['status'] == 200]
    return matches[0] if len(matches) == 1 else None


def _grid_rows_prefix_match(probe_rows, seed_rows):
    return (isinstance(probe_rows, list) and isinstance(seed_rows, list)
            and len(probe_rows) >= len(seed_rows)
            and all(_grid_exact_match(probe_rows[index], seed_rows[index])
                    for index in range(len(seed_rows))))


def _note_direct_ignored(capture, endpoint, sequence):
    if type(sequence) is not int or sequence <= 0:
        return False
    ignored = getattr(capture, '_direct_ignored_pages', None)
    if not isinstance(ignored, dict):
        ignored = {}
        setattr(capture, '_direct_ignored_pages', ignored)
    ignored.setdefault(endpoint, set()).add(sequence)
    return True


def _reviewed_grid_probe_query(endpoint, seed, record_id, total, scope):
    from coretax_json import CORPORATE_L4_GRID_URL, _UnsupportedMetadata

    if (not isinstance(seed, dict) or seed.get('First') != 0
            or type(seed.get('Rows')) is not int or not 0 < seed['Rows'] < 100
            or type(total) is not int or total <= seed.get('Rows')):
        return None
    try:
        if endpoint == CORPORATE_L4_GRID_URL:
            from coretax_corporate_projection_l4 import _l4_reviewed_query
            period = _reviewed_l4_period(scope)
            accepted = _l4_reviewed_query(seed, record_id, 0, period)
            return _l4_reviewed_query(
                {**accepted, 'First': 0, 'Rows': 100}, record_id, 0, period)
        from coretax_corporate_projection import _reviewed_unfiltered_grid_query
        accepted = _reviewed_unfiltered_grid_query(
            seed, record_id, 0, reason='unsupported_direct_grid_query')
        return _reviewed_unfiltered_grid_query(
            {**accepted, 'First': 0, 'Rows': 100}, record_id, 0, size=100,
            reason='unsupported_direct_grid_query')
    except _UnsupportedMetadata:
        return None


def _reviewed_l4_period(scope):
    from coretax_json import _UnsupportedMetadata

    year = scope[1] if isinstance(scope, (list, tuple)) and len(scope) >= 2 else None
    if type(year) is not str or not re.fullmatch(r'[0-9]{4}', year) or year == '0000':
        raise _UnsupportedMetadata('unsupported_corporate_l4_transport_period')
    return '0112' + year


def _reviewed_grid_probe_matches(probe_raw, seed_raw, probe_query, total, endpoint):
    from coretax_json import _UnsupportedMetadata
    from coretax_l3b_native import _payload

    try:
        _reviewed_grid_page_total(endpoint, probe_query, probe_raw, total)
        probe_rows = _payload(probe_raw)['Data']
        seed_rows = _payload(seed_raw)['Data']
    except _UnsupportedMetadata:
        return False
    return _grid_rows_prefix_match(probe_rows, seed_rows)


def _l9_group_probe_query(query, record_id, group, total):
    from coretax_l9_pagination import valid_query

    if (not valid_query(query, record_id, group) or query['First'] != 0
            or query['Rows'] not in (10, 50)
            or type(total) is not int or total <= query['Rows']):
        return None
    probe = {**query, 'First': 0, 'Rows': 100}
    return probe if valid_query(probe, record_id, group) else None


def _l9_group_probe_matches(probe_raw, seed_raw, probe_query, total):
    from coretax_json import _UnsupportedMetadata
    from coretax_l3b_native import _payload
    from coretax_l9_pagination import page_shape

    try:
        payload = _payload(probe_raw)
        declared = _grid_declared_total(payload)
        if declared is not None and declared != total:
            raise JsonSafetyError('Corporate L9 group total changed during initialization')
        page_shape(probe_query, payload, expected_total=total)
        probe_rows = payload['Data']
        seed_rows = _payload(seed_raw)['Data']
    except _UnsupportedMetadata:
        return False
    return _grid_rows_prefix_match(probe_rows, seed_rows)


def _grid_probe_send(capture, endpoint, query, *, js, spec, bound, deadline,
                     check_cancel, matches, set_gate=None,
                     byte_message='Direct grid response contradicts original bytes'):
    from coretax_portal_request import CORETAX_SESSION_PREFIX

    if callable(set_gate):
        set_gate('page_size_probe')
    if not bound() or capture._seen >= capture._limits['responses']:
        return 'stop', None
    before = capture._seen
    remaining = int((deadline - time.monotonic()) * 1000)
    if remaining <= 0:
        return 'stop', None
    reply = capture._component_document.evaluate(js, {**spec, 'origin': ORIGIN,
        'method': 'POST', 'path': urlparse(endpoint).path, 'body': query,
        'rawResponse': True, 'tokenPrefix': CORETAX_SESSION_PREFIX,
        'timeoutMs': min(8000, remaining), 'maxChars': 4 * 1024 * 1024})
    capture._cancel(check_cancel)
    if isinstance(reply, dict) and reply.get('status') in (401, 403):
        capture._reason('authorization-rejected')
        return 'stop', None
    if (not bound() or not isinstance(reply, dict) or reply.get('status') != 200
            or not isinstance(reply.get('raw'), str)):
        return 'stop', None
    packet = capture._l3b_take_packet(endpoint, query, 'POST',
        min(deadline, time.monotonic() + 8), check_cancel, after=before)
    if packet is None:
        return 'stop', None
    if packet != reply['raw'].encode('utf-8'):
        raise JsonSafetyError(byte_message)
    if matches(packet):
        return 'adopted', None
    sequence = _grid_probe_sequence(capture, endpoint, query, before)
    return ('rejected', sequence) if sequence is not None else ('stop', None)


def _reviewed_grid_prepare_plan(capture, endpoint, seed, seed_raw, total, seed_plan,
                                record_id, scope, seed_sequence, js, spec, bound,
                                deadline, check_cancel, set_gate=None):
    probe_query = _reviewed_grid_probe_query(endpoint, seed, record_id, total, scope)
    if (probe_query is None
            or capture._seen + len(seed_plan) > capture._limits['responses']):
        return seed, seed_plan, seed_plan
    offsets = range(0, max(total, 1), 100)
    probe_plan = [{**probe_query, 'First': first} for first in offsets]
    if len(probe_plan) > len(seed_plan):
        return seed, seed_plan, seed_plan
    outcome, sequence = _grid_probe_send(
        capture, endpoint, probe_query,
        js=js, spec=spec, bound=bound, deadline=deadline, check_cancel=check_cancel,
        matches=lambda raw: _reviewed_grid_probe_matches(
            raw, seed_raw, probe_query, total, endpoint),
        set_gate=set_gate)
    if outcome == 'stop':
        return None
    if outcome == 'adopted':
        if not _note_direct_ignored(capture, endpoint, seed_sequence):
            return None
        return probe_query, probe_plan, [seed, *probe_plan]
    if sequence is None or not _note_direct_ignored(capture, endpoint, sequence):
        return None
    return seed, seed_plan, [seed, probe_query, *seed_plan[1:]]


def _l9_group_prepare_plan(capture, endpoint, group, query, seed_raw, total, max_pages,
                           record_id, seed_sequence, js, spec, bound, deadline,
                           check_cancel, set_gate=None):
    from coretax_l9_pagination import plan

    seed_plan = plan(query, total, max_pages)
    if seed_plan is None:
        return None
    natural = query['First'] == 0
    headroom = len(seed_plan) - (1 if natural else 0)
    if capture._seen + headroom > capture._limits['responses']:
        return None
    if not natural:
        return None, seed_plan, seed_plan + [query]
    probe_query = _l9_group_probe_query(query, record_id, group, total)
    if (probe_query is None
            or capture._seen + len(seed_plan) > capture._limits['responses']):
        return query, seed_plan, seed_plan
    probe_plan = plan(probe_query, total, max_pages)
    if probe_plan is None or len(probe_plan) > len(seed_plan):
        return query, seed_plan, seed_plan
    outcome, sequence = _grid_probe_send(
        capture, endpoint, probe_query,
        js=js, spec=spec, bound=bound, deadline=deadline, check_cancel=check_cancel,
        matches=lambda raw: _l9_group_probe_matches(raw, seed_raw, probe_query, total),
        set_gate=set_gate,
        byte_message='Direct L9 group response contradicts original bytes')
    if outcome == 'stop':
        return None
    if outcome == 'adopted':
        if not _note_direct_ignored(capture, endpoint, seed_sequence):
            return None
        return probe_query, probe_plan, [query, *probe_plan]
    if sequence is None or not _note_direct_ignored(capture, endpoint, sequence):
        return None
    return query, seed_plan, [query, probe_query, *seed_plan[1:]]


class _ReviewedGridMixin:
    """Cohesive DetailJsonCapture behavior; no instance state of its own."""

    def reviewed_grid_ignored_sequences(self, endpoint):
        return set(getattr(self, '_direct_ignored_pages', {}).get(endpoint, ()))

    def acquire_reviewed_grid(self, table, record, endpoint, max_pages, check_cancel, deadline):
        """Acquire missing L4/L10-A/L11-A pages from one admitted natural seed.

        Never change a paginator or invent a query. The same existing projection
        and checkpoint contracts consume the original observed packets.
        """
        from playwright.sync_api import Error as PlaywrightError

        from coretax_json import CORPORATE_L10A_GRID_URL, CORPORATE_L4_GRID_URL, _UnsupportedMetadata
        from coretax_l3b_native import _reviewed_url
        from coretax_portal_request import CORETAX_BROWSER_REQUEST

        roles = _reviewed_grid_roles()
        role = roles.get(endpoint)
        owner, complete, pages, total = None, False, 0, None
        table_ordinal = role[3] if role is not None else None
        started = time.monotonic()
        self._cancel(check_cancel)
        try:
            self._verify_binding()
            scope = _reviewed_url(record)
            if (role is None or not self.l3b_api_first or self._result is not None or self._reasons
                    or scope is None or scope[0] != self._bound_url or record['record_id'] != self.record_id
                    or table.page is not self._bound
                    or getattr(self.context, '_spt_financial_route_policy', None) != 'service_workers_blocked'
                    or self.observe_component_lifetime(check_cancel=check_cancel) is None):
                return False
            owner = table.element_handle(timeout=1000)
            if owner is None:
                return False
            form_selector, grid_selector, table_count, _, progress_label = role
            guard = """(doc, spec) => {
                const t=spec.table, grid=t?.closest(spec.grid), form=grid?.closest(spec.form);
                const panel=form?.closest('.p-tabview-panel'), wrap=t?.closest('ui-grid');
                const visible=e=>e?.isConnected && e.getClientRects().length &&
                    getComputedStyle(e).visibility==='visible';
                return !!(doc===document && location.href===spec.route &&
                    visible(t) && visible(grid) && visible(form) && visible(panel) &&
                    document.querySelectorAll(spec.form).length===1 &&
                    form.querySelectorAll(spec.grid).length===1 &&
                    form.querySelectorAll('table').length===spec.tableCount &&
                    grid.querySelectorAll('ui-grid').length===1 && grid.contains(wrap) &&
                    wrap?.querySelectorAll('p-table').length===1 &&
                    wrap.querySelector('p-table')===t && t.querySelectorAll('table').length===1 &&
                    t.closest(spec.form)===form && navigator.language==='id-ID' &&
                    Intl.DateTimeFormat().resolvedOptions().timeZone==='Asia/Jakarta');
            }"""
            spec = {'table': owner, 'form': form_selector, 'grid': grid_selector,
                    'tableCount': table_count, 'route': self._bound_url}

            def bound():
                self._cancel(check_cancel)
                self._verify_binding()
                if self._reasons or time.monotonic() >= deadline:
                    return False
                ok = self._component_document.evaluate(guard, spec)
                self._cancel(check_cancel)
                self._verify_binding()
                return ok is True and not self._reasons and time.monotonic() < deadline

            if not bound():
                return False
            observations = [item for item in _scoped_observations(self) if item['url'] == endpoint]
            if len(observations) != 1:
                return False
            initial = observations[0]
            query = initial['request_json']
            if isinstance(query, dict) and 'ReturnSheetRecordId' in query and query['ReturnSheetRecordId'] != self.record_id:
                raise JsonSafetyError('Observed direct grid belongs to a different selected return')
            if (not isinstance(query, dict) or initial['method'] != 'POST'
                    or initial['frame_url'] != self._bound_url or initial['status'] not in (None, 200)):
                return False
            if endpoint == CORPORATE_L4_GRID_URL:
                # _reviewed_url already proved an exact annual period.
                from coretax_corporate_projection_l4 import _l4_reviewed_query
                seed = _l4_reviewed_query(
                    query, self.record_id, query.get('First'), _reviewed_l4_period(scope))
            else:
                from coretax_corporate_projection import _reviewed_unfiltered_grid_query
                seed = _reviewed_unfiltered_grid_query(query, self.record_id, query.get('First'),
                                                      reason='unsupported_direct_grid_query')

            def take(q, after):
                return self._l3b_take_packet(endpoint, q, 'POST', min(deadline, time.monotonic()+8),
                                             check_cancel, after=after)

            raw = take(seed, initial['sequence']-1)
            if raw is None or not bound():
                return False
            total = _reviewed_grid_page_total(endpoint, seed, raw)
            offsets = range(0, max(total, 1), seed['Rows'])
            if (type(max_pages) is not int or not 1 <= len(offsets) <= min(max_pages, 1000)
                    or self._seen + len(offsets)-1 > self._limits['responses']):
                return False
            seed_plan = [{**seed, 'First': first} for first in offsets]
            js = ('async (doc, spec) => {const same = ' + guard + ';'
                  'if (!same(doc,spec)) return null;'
                  'const reply = await (' + CORETAX_BROWSER_REQUEST + ')(spec);'
                  'return same(doc,spec) ? reply : null;}')
            prepared = _reviewed_grid_prepare_plan(
                self, endpoint, seed, raw, total, seed_plan, self.record_id,
                scope, initial['sequence'], js, spec, bound, deadline, check_cancel)
            if prepared is None:
                return False
            first_captured, queries, expected = prepared
            complete_plan, pages = _reviewed_grid_send_plan(
                self, endpoint, queries, first_captured, total, js=js, spec=spec,
                bound=bound, deadline=deadline, check_cancel=check_cancel,
                progress_label=progress_label)
            if not complete_plan:
                return False
            if not bound() or self.observe_component_lifetime(check_cancel=check_cancel) is None or not bound():
                return False
            # No unplanned request or unexplained duplicate earns a binding.
            actual = [item['request_json'] for item in _scoped_observations(self) if item['url'] == endpoint]
            if sorted(json.dumps(q, sort_keys=True) for q in actual) != sorted(json.dumps(q, sort_keys=True) for q in expected):
                return False
            complete = True
            return True
        except _UnsupportedMetadata:
            self._cancel(check_cancel)
            return False
        except PlaywrightError:
            # No retry and no direct binding on driver failure. If the
            # selected page changed or Stop fired, keep the fatal refusal.
            self._cancel(check_cancel)
            self._verify_binding()
            return False
        finally:
            if owner is not None:
                try:
                    owner.dispose()
                except Exception:
                    diagnostics.record('corporate.direct_grid_cleanup_failed', level='WARNING')
            diagnostics.record(
                'corporate.l10a_direct_acquisition' if endpoint == CORPORATE_L10A_GRID_URL
                else 'corporate.l4_direct_acquisition' if endpoint == CORPORATE_L4_GRID_URL
                else 'corporate.l11a_direct_acquisition',
                table_ordinal=table_ordinal,
                status='COMPLETE' if complete else 'PARTIAL', pages=pages, total=total,
                duration_ms=(time.monotonic()-started)*1000)

def _l3b_history_has_success(observations, url, method, query, seq, history_after):
    """A finished 200 for the same query between history_after and seq contradicts custody."""
    earlier = [item for item in observations
               if item['url'] == url and item['method'] == method
               and item['request_json'] == query
               and history_after < item['sequence'] < seq]
    return any(item['status'] == 200 for item in earlier)


class _L3bPacketMixin:
    """Cohesive DetailJsonCapture behavior; no instance state of its own."""

    def _l3b_take_packet(self, url, query, method, deadline, check_cancel, *, after=0, sequence=None,
                         history_after=None):
        # Exactly one finished, nonredirected response from the existing owned
        # observer. Do not infer custody from the in-page fetch return.
        while time.monotonic() < deadline:
            self._cancel(check_cancel)
            self._verify_binding()
            if self._reasons:
                return None
            matches = [item for item in _scoped_observations(self)
                       if item['url'] == url and item['method'] == method
                       and item['request_json'] == query and item['sequence'] > after
                       and (sequence is None or item['sequence'] == sequence)]
            if len(matches) > 1:
                return None
            if matches:
                seq = matches[0]['sequence']
                if history_after is not None and _l3b_history_has_success(
                        _scoped_observations(self), url, method, query, seq, history_after):
                    # A retry must only trail failed attempts: an earlier
                    # finished 200 for the same query contradicts the reply
                    # the transport returned and refuses custody.
                    return None
                found = [(req, entry) for req, entry in self._requests.items()
                         if entry['sequence'] == seq]
                if len(found) != 1:
                    return None
                req, entry = found[0]
                if (getattr(req, 'redirected_from', None) is not None
                        or getattr(req, 'redirected_to', None) is not None
                        or entry['state'] == 'failed'):
                    return None
                if entry['state'] == 'finished' and entry.get('response') is not None:
                    # Response metadata can trail the finished state in the
                    # driver's dispatch order; wait for it above instead of
                    # failing the packet on a transient metadata window.
                    if entry.get('status') != 200:
                        return None
                    try:
                        raw = self._process(entry, deadline, check_cancel, maximum_bytes=4 * 1024 * 1024)
                    finally:
                        self._requests.pop(req, None)
                    self._cancel(check_cancel)
                    self._verify_binding()
                    return raw if (time.monotonic() < deadline and isinstance(raw, bytes)
                                   and len(raw) <= 4 * 1024 * 1024) else None
            self._bound.wait_for_timeout(min(50, max(1, (deadline - time.monotonic()) * 1000)))
        return None
    def _l3b_take_catalog(self, deadline, check_cancel):
        from coretax_json import CORPORATE_L3_REFERENCE_URLS

        url = CORPORATE_L3_REFERENCE_URLS['TAX_TYPE_BY_OTHER_PARTIES']

        def sequences():
            return sorted(item['sequence'] for item in _scoped_observations(self)
                          if item['url'] == url and item['method'] == 'GET' and item['request_json'] is None)

        while time.monotonic() < deadline:
            self._cancel(check_cancel)
            if self._reasons:
                return None
            observed = sequences()
            if observed:
                break
            self._bound.wait_for_timeout(min(50, max(1, (deadline - time.monotonic()) * 1000)))
        else:
            return None

        # Check byte agreement before paging L3-B. Provider-bound projection
        # and replay verify the full snapshot again from the original packets.
        original = None
        for sequence in observed:
            body = self._l3b_take_packet(url, None, 'GET', deadline, check_cancel, sequence=sequence)
            if body is None:
                return None
            if original is not None and body != original:
                raise JsonSafetyError('Corporate L3-B catalog snapshot changed')
            original = body
        return original if not self._reasons and sequences() == observed else None
    def _notify_attachment_progress(self, label, done, total, mode, verified=None):
        callback = getattr(self, 'on_attachment_progress', None)
        if not callable(callback):
            return
        try:
            callback(label, done, total, verified, mode=mode)
        except (RuntimeError, ValueError):  # Progress raises only these when terminal/invalid.
            pass

    def report_attachment_fallback(self):
        """Bounded L3-B reset at the verified DOM fallback boundary; no new RPC."""
        self._notify_attachment_progress('L3-B', 0, None, 'fallback')

    def report_reviewed_grid_progress(self, label, pages, page_total, mode='direct_api'):
        """Verified Corporate L4/L10-A/L11-A grid page boundary; no row values."""
        if (label not in ('L4', 'L10-A', 'L11-A') or not getattr(self, 'l3b_api_first', False)
                or type(pages) is not int or pages < 1
                or type(page_total) is not int or page_total < pages):
            return
        self._reviewed_grid_progress_label = label
        self._reviewed_grid_progress_reported = True
        self._corporate_last_progress_family = 'reviewed_grid'
        self._notify_attachment_progress(label, pages, page_total, mode)

    def report_reviewed_grid_fallback(self):
        """One independent reset after reviewed-grid progress enters DOM fallback."""
        label = getattr(self, '_reviewed_grid_progress_label', None)
        if (not label or not getattr(self, '_reviewed_grid_progress_reported', False)
                or getattr(self, '_reviewed_grid_fallback_reported', False)):
            return
        self._reviewed_grid_fallback_reported = True
        self._notify_attachment_progress(label, 0, None, 'fallback')

    def report_masa_grid_progress(self, role_token, pages, page_total, mode='direct_api'):
        """Verified Masa/PPh21 grid page boundary; counts never identify a row."""
        label = _MASA_FAMILY_ALIASES.get(role_token)
        if label is None or not getattr(self, 'masa_api_first', False):
            return
        if mode not in ('direct_api', 'observed_json', 'dom', 'fallback'):
            return
        self._masa_progress_label = label
        self._masa_progress_reported = True
        self._notify_attachment_progress(label, pages, page_total, mode)

    def report_masa_attachment_fallback(self):
        """One reset after visible Masa direct progress enters whole-record DOM fallback."""
        label = getattr(self, '_masa_progress_label', None)
        if (not label or not getattr(self, '_masa_progress_reported', False)
                or getattr(self, '_masa_fallback_reported', False)):
            return
        self._masa_fallback_reported = True
        self._notify_attachment_progress(label, 0, None, 'fallback')

    def report_attachment_dom_progress(self, pages):
        """Verified DOM fallback page count; the DOM row total is not a page total."""
        self._notify_attachment_progress('L3-B', pages, None, 'dom')

    def _report_l3b_progress(self, pages, total):
        # Counts only; never expose query parameters, identity or source rows.
        # Best-effort console output cannot authorize or interrupt capture.
        diagnostics.record('corporate.l3b_api_progress', pages=pages, total=total,
                           percent=100 * pages // total)
        try:
            print(f'L3-B API: {pages}/{total} pages ({100 * pages / total:.1f}%)', flush=True)
        except (OSError, ValueError):
            pass
        self._notify_attachment_progress('L3-B', pages, total, 'direct_api')
        self._l3b_api_progress_reported = True
        self._corporate_last_progress_family = 'l3b'

class _L3bPaginatorMixin:
    """Cohesive DetailJsonCapture behavior; no instance state of its own."""

    def _initialize_l3b_paginator(self, owner, initial, total, deadline, check_cancel, bound):
        """At most one size selection and one First click; observe fresh packets."""
        from coretax_browser import _overlay_wait, _DeadlineExpired
        from coretax_json import CORPORATE_L3_GRID_URL
        from coretax_l3b_native import _grid_request
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

        page = self._bound
        query = initial['request_json']
        current = initial
        state_js = """t => {
            const w=t.closest('p-table');
            const one=s=>{const a=w.querySelectorAll(s);return a.length===1?a[0]:null};
            const label=one('.p-paginator-rpp-options .p-dropdown-label');
            const marker=one('.p-paginator-current'), prev=one('.p-paginator-prev');
            if(!label||!marker||!prev)return null;
            return {size:label.textContent.trim(), marker:marker.textContent,
                    first:prev.matches(':disabled,[disabled],.p-disabled')};
        }"""

        def state():
            if not bound():
                return None
            value = owner.evaluate(state_js)
            return value if bound() else None

        def matches(value, q):
            if not isinstance(value, dict):
                return False
            match = re.search(r'(?:dari|of)\s+([0-9]+(?:[.,][0-9]{3})*)(?![0-9.,])',
                              value.get('marker') or '', re.I)
            return (match is not None and int(re.sub(r'[^0-9]', '', match[1])) == total
                    and value.get('size') == str(q['Rows']) and value.get('first') == (q['First'] == 0))

        def fresh(after, size):
            # Do not infer a new request from a changed label. All fresh
            # observations must belong to this exact document/record/query.
            while time.monotonic() < deadline and bound():
                found = [item for item in _scoped_observations(self)
                         if item['url'] == CORPORATE_L3_GRID_URL and item['sequence'] > after]
                if len(found) > 1:
                    return None
                if found:
                    item = found[0]
                    q = item['request_json']
                    if (item['method'] != 'POST' or item['frame_url'] != self._bound_url
                            or not _grid_request(q, query['ReturnSheetRecordId'], query['PeriodYear'])
                            or q['Rows'] != size or item['status'] not in (None, 200)):
                        return None
                    entries = [e for e in self._requests.values() if e['sequence'] == item['sequence']]
                    if len(entries) != 1 or entries[0]['state'] == 'failed':
                        return None
                    if entries[0]['state'] == 'finished' and item['status'] == 200 and matches(state(), q):
                        _overlay_wait(page, deadline, check_cancel)
                        final = [e for e in _scoped_observations(self)
                                 if e['url'] == CORPORATE_L3_GRID_URL and e['sequence'] > after]
                        return item if final == [item] and matches(state(), q) else None
                page.wait_for_timeout(50)
            return None

        value = state()
        if not matches(value, query):
            return None, 'initial_state'
        diagnostics.record('corporate.l3b_native_pagination', l3b_native_gate='initial_state_verified',
                           page_rows=query['Rows'], l3b_native_offset=query['First'], total=total)
        try:
            if query['Rows'] != 10:
                # The only visible options must appear after opening the
                # uniquely owned dropdown. Never write localStorage or call
                # an unobserved page-size RPC.
                lists = page.locator('.p-dropdown-items:visible')
                options = lists.locator('li:visible')
                if lists.count() or not bound():
                    return None, 'size_control'
                opened = owner.evaluate("""t => {
                    const w=t.closest('p-table');
                    const a=w.querySelectorAll('.p-paginator-rpp-options .p-dropdown-trigger');
                    if(a.length!==1||!a[0].getClientRects().length||
                       a[0].closest('[aria-disabled="true"],.p-disabled'))return false;
                    a[0].click();return true;
                }""")
                if not opened:
                    return None, 'size_control'
                options.first.wait_for(state='visible', timeout=max(1, min(5000, int((deadline-time.monotonic())*1000))))
                choices = [i for i, label in enumerate(options.all_inner_texts()) if label.strip() == '10']
                if lists.count() != 1 or len(choices) != 1 or not bound():
                    return None, 'size_option'
                before = self._seen
                options.nth(choices[0]).click(timeout=max(1, min(5000, int((deadline-time.monotonic())*1000))))
                current = fresh(before, 10)
                if current is None:
                    return None, 'size_response'
            if current['request_json']['First'] != 0:
                before = self._seen
                clicked = owner.evaluate("""t => {
                    const w=t.closest('p-table');
                    const a=w.querySelectorAll('.p-paginator-first');
                    if(a.length!==1||!a[0].getClientRects().length||
                       a[0].matches(':disabled,[disabled],.p-disabled')||
                       a[0].closest('[aria-disabled="true"]'))return false;
                    a[0].click();return true;
                }""") if bound() else False
                if not clicked:
                    return None, 'first_control'
                current = fresh(before, 10)
                if current is None or current['request_json']['First'] != 0:
                    return None, 'first_response'
            if not matches(state(), current['request_json']) or current['request_json']['Rows'] != 10:
                return None, 'reset_state'
            diagnostics.record('corporate.l3b_native_pagination', l3b_native_gate='seed_state_verified',
                               page_rows=10, l3b_native_offset=0, total=total)
            return current, None
        except (PlaywrightTimeoutError, _DeadlineExpired):
            self._cancel(check_cancel)
            return None, 'reset_timeout'

_L3B_GUARD_JS = """(doc, spec) => {
                const t=spec.table, grid=t?.closest('rshshr-citr-l3-grid2');
                const form=grid?.closest('rshshr-citr-l3-form');
                const wrapper=t?.closest('p-table');
                const marker=wrapper?.querySelectorAll('.p-paginator-current');
                const prev=wrapper?.querySelectorAll('.p-paginator-prev');
                const next=wrapper?.querySelectorAll('.p-paginator-next');
                return !!(doc === document && location.href === spec.route && t?.isConnected &&
                    form && form.querySelectorAll('rshshr-citr-l3-grid2').length === 1 &&
                    grid.querySelectorAll('table').length === 1 && wrapper &&
                    wrapper.querySelectorAll('table').length === 1 && marker?.length === 1 &&
                    marker[0].textContent === spec.marker &&
                    (spec.total <= 10 || (prev?.length === 1 && next?.length === 1 &&
                       !next[0].matches('[disabled],.p-disabled'))) &&
                    !wrapper.querySelector('.p-paginator-prev:not([disabled]):not(.p-disabled)') &&
                    wrapper.querySelector('.p-paginator-rpp-options .p-dropdown-label')?.textContent?.trim() === '10' &&
                    navigator.language === 'id-ID' &&
                    Intl.DateTimeFormat().resolvedOptions().timeZone === 'Asia/Jakarta');
            }"""


def _l3b_bound(capture, owner, deadline, check_cancel):
    capture._cancel(check_cancel)
    capture._verify_binding()
    if capture._reasons or time.monotonic() >= deadline:
        return False
    ok = capture._component_document.evaluate("""(doc, spec) => {
        const t=spec.table, grid=t?.closest('rshshr-citr-l3-grid2');
        const w=t?.closest('p-table'), f=grid?.closest('rshshr-citr-l3-form');
        return doc===document && location.href===spec.route && !!t?.isConnected &&
            !!f && f.querySelectorAll('rshshr-citr-l3-grid2').length===1 &&
            grid.querySelectorAll('table').length===1 && !!w &&
            w.querySelectorAll('table').length===1 && !!t.getClientRects().length &&
            navigator.language==='id-ID' &&
            Intl.DateTimeFormat().resolvedOptions().timeZone==='Asia/Jakarta';
    }""", {'table': owner, 'route': capture._bound_url})
    capture._cancel(check_cancel)
    capture._verify_binding()
    return ok is True and not capture._reasons and time.monotonic() < deadline


def _l3b_guard_check(capture, guard, spec, deadline, check_cancel):
    capture._cancel(check_cancel)
    capture._verify_binding()
    if capture._reasons or time.monotonic() >= deadline:
        return False
    guarded = capture._component_document.evaluate(guard, spec) is True
    capture._cancel(check_cancel)
    capture._verify_binding()
    return guarded and not capture._reasons and time.monotonic() < deadline


def _l3b_footer_matches(payload, snapshot):
    from coretax_corporate_projection_l3 import _l3_integer, _l3_usd_exact
    from coretax_masa_bindings import _number
    from coretax_l3b_native import _payload
    amounts = _payload(payload)
    if not isinstance(amounts, dict) or set(amounts) != {'TaxBase', 'IncomeTax', 'IncomeTaxUsd'}:
        return False
    _l3_usd_exact(amounts['IncomeTaxUsd'], nullish=True)
    totals = [_number(str(_l3_integer(amounts[key], nullish=True)), 0, locale='id-ID')
              for key in ('TaxBase', 'IncomeTax')]
    foot = snapshot.get('footer')
    return not (not isinstance(foot, list) or len(foot) != 3
                or any(not isinstance(row, list) or len(row) != 4 for row in foot)
                or foot[0][0] not in ('TOTAL', 'JUMLAH') or foot[0][1:3] != totals)


def _l3b_probe_and_tail(self, *, js, spec, deadline, check_cancel, check, take,
                       seed_observation, seed, total, scope, max_pages, labels, seen,
                       last_date, plan, pages, started, gate, _L3B_PAGE_JITTER_MS, diag):
    """Owned in-page send, L3-B probe adoption and direct tail dispatch.

    Extracted from acquire_l3b_pages to keep the acquisition unit under the
    length ratchet. Early stops return ('stop', gate, pages); the caller owns
    the final snapshot, component lifetime and the PARTIAL/COMPLETE finally.
    """
    from urllib.parse import urlparse
    from coretax_json import CORPORATE_L3_GRID_URL, ORIGIN, _UnsupportedMetadata
    from coretax_portal_request import CORETAX_SESSION_PREFIX, send_with_retry
    from coretax_l3b_native import (
        _NATIVE_REQUEST_MS, _payload, native_l3b_plan, native_l3b_rows,
        _NATIVE_PROBE_SIZES, _NATIVE_PROBE_MIN_TOTAL,
        native_l3b_probe_matches, native_l3b_probe_query)

    try:
        def send(query, remaining):
            request = {**spec, 'origin': ORIGIN, 'method': 'POST',
                'path': urlparse(CORPORATE_L3_GRID_URL).path, 'body': query,
                'rawResponse': True, 'tokenPrefix': CORETAX_SESSION_PREFIX,
                'timeoutMs': min(_NATIVE_REQUEST_MS, remaining), 'maxChars': 4 * 1024 * 1024,
                'retry': True}
            first_seen = self._seen
            last_seen = [first_seen]

            def fetch(_request=None):
                # Recompute the remaining budget immediately before every
                # dispatch so a retry never runs past the acquisition
                # deadline with a stale timeout.
                left = int((deadline - time.monotonic()) * 1000)
                if left <= 0:
                    return None
                request['timeoutMs'] = min(_NATIVE_REQUEST_MS, left)
                last_seen[0] = self._seen
                return self._component_document.evaluate(js, request)
            # The absolute deadline bounds every retry backoff and rate
            # wait; custody spans the whole attempt history so a repeated
            # or contradictory packet can never be silently skipped.
            return (send_with_retry(fetch, request, check_cancel=check_cancel,
                                    deadline=deadline), first_seen, last_seen[0])

        # One larger-page probe after the verified seed; failure keeps size 10.
        page_size = seed_observation['request_json']['Rows']
        if total > page_size and total >= _NATIVE_PROBE_MIN_TOTAL:
            gate = 'page_size_probe'
            for size in _NATIVE_PROBE_SIZES:
                remaining = int((deadline - time.monotonic()) * 1000)
                probe_query = native_l3b_probe_query(seed_observation['request_json'], self.record_id, scope[1], size)
                larger = native_l3b_plan(seed_observation['request_json'], total, self.record_id, scope[1], max_pages, size)
                if (probe_query is None or larger is None or remaining <= 0
                        or self._seen + len(larger) > self._limits['responses']):
                    continue
                reply, probe_first, probe_last_seen = send(probe_query, remaining)
                self._cancel(check_cancel)
                if isinstance(reply, dict) and reply.get('status') in (401, 403):
                    self._reason('authorization-rejected')
                    return ('stop', gate, pages)
                if not isinstance(reply, dict) or reply.get('status') != 200 or not isinstance(reply.get('raw'), str):
                    self._l3b_probe_receipts.append({'query': probe_query, 'adopted': False})
                    continue
                if not native_l3b_probe_matches(reply['raw'], seed_observation['request_json'], seed,
                                                total, self.record_id, scope[1], size):
                    self._l3b_probe_receipts.append({'query': probe_query, 'adopted': False})
                    continue
                # Bind the successful probe into captured custody and
                # validate every adopted row before the larger plan wins.
                gate = 'probe_packet'
                probe_raw = take(CORPORATE_L3_GRID_URL, probe_query, after=probe_last_seen,
                                 history_after=probe_first)
                if probe_raw is None:
                    self._l3b_probe_receipts.append({'query': probe_query, 'adopted': False})
                    continue
                if probe_raw != reply['raw'].encode('utf-8'):
                    raise JsonSafetyError('Direct L3-B response contradicts captured original bytes')
                gate = 'probe_projection'
                try:
                    probe_projected, probe_keys, probe_last = native_l3b_rows(
                        probe_raw, probe_query, total, labels, set(), None)
                    probe_rows = _payload(probe_raw)['Data'] or []
                    seed_rows = _payload(seed)['Data'] or []
                    prefix = len(seed_rows)
                    # Rows past the seed prefix must be new identities that
                    # continue the seed's date order; the prefix itself is
                    # already raw-equal to the seed rows.
                    if any(row.get('RecordId') in seen for row in probe_rows[prefix:]):
                        self._l3b_probe_receipts.append({'query': probe_query, 'adopted': False})
                        continue
                    if probe_rows[prefix:] and last_date is not None:
                        first_extra = probe_projected[prefix][7]
                        if tuple(reversed(first_extra.split('-'))) < last_date:
                            self._l3b_probe_receipts.append({'query': probe_query, 'adopted': False})
                            continue
                except _UnsupportedMetadata:
                    self._l3b_probe_receipts.append({'query': probe_query, 'adopted': False})
                    continue
                plan, page_size = larger, size
                self._l3b_adopted_probe = probe_query
                self._l3b_probe_receipts.append({'query': probe_query, 'adopted': True})
                seen.update(probe_keys)
                last_date = probe_last
                pages = 1
                self._report_l3b_progress(pages, len(plan))
                break
        if plan is None:
            # The 10-row plan exceeded the page budget and no larger probe
            # was adopted; the native path cannot enumerate this return.
            gate = 'page_budget'
            return ('stop', gate, pages)
        for index, query in enumerate(plan[1:]):
            gate = 'page_guard'
            if not check():
                return ('stop', gate, pages)
            if index and _L3B_PAGE_JITTER_MS[1] > 0:
                # Pacing between direct reads mirrors the DOM path (API-5).
                _sleep(random.uniform(*_L3B_PAGE_JITTER_MS) / 1000)  # nosec B311
            remaining = int((deadline - time.monotonic()) * 1000)
            if remaining <= 0:
                return ('stop', gate, pages)
            if pages >= 5:
                # SCR-1: measure throughput early; abandon the native path
                # when the measured ETA cannot fit the remaining budget.
                elapsed = time.monotonic() - started
                if elapsed > 0 and remaining < elapsed / pages * (len(plan) - pages) * 1000:
                    gate = 'eta_exceeded'
                    self._reason('eta-exceeded')
                    return ('stop', gate, pages)
            gate = 'page_transport'
            reply, page_first, page_last_seen = send(query, remaining)
            self._cancel(check_cancel)
            if isinstance(reply, dict) and reply.get('status') in (401, 403):
                self._reason('authorization-rejected')
                return ('stop', gate, pages)
            if (not check() or not isinstance(reply, dict) or reply.get('status') != 200
                    or not isinstance(reply.get('raw'), str)):
                return ('stop', gate, pages)
            gate = 'page_packet'
            raw = take(CORPORATE_L3_GRID_URL, query, after=page_last_seen,
                       history_after=page_first)
            if raw is None:
                return ('stop', gate, pages)
            if raw != reply['raw'].encode('utf-8'):
                raise JsonSafetyError('Direct L3-B response contradicts captured original bytes')
            gate = 'page_projection'
            _, keys, last_date = native_l3b_rows(raw, query, total, labels, seen, last_date)
            seen.update(keys)
            pages += 1
            if pages % 25 == 0 or pages == len(plan):
                self._report_l3b_progress(pages, len(plan))

        return ('ok', gate, pages)
    finally:
        diag['gate'] = gate
        diag['pages'] = pages
        # Only an exception propagating through the helper leaves the
        # caller's own gate/pages stale; then diag carries the active
        # helper gate. A normal return (including a ('stop', ...) tuple)
        # leaves the caller tuple assignment and later final-phase gates
        # authoritative.
        if sys.exc_info()[0] is not None:
            diag['crossed_exception'] = True


class _L3bPagesMixin:
    """Cohesive DetailJsonCapture behavior; no instance state of its own."""

    def acquire_l3b_pages(self, table, record, max_pages, check_cancel):
        """Opt-in native acquisition; original packets still pass all v1 gates."""
        from coretax_browser import TABLE_JS
        from coretax_corporate_projection_l3 import (
            _L3_HEADERS, _L3_FOOTER_SPANS,
        )
        from coretax_corporate_projection_l11c import _project_corporate_catalog
        from coretax_json import CORPORATE_L3_GRID_URL, CORPORATE_L3_FOOTER_URL, _UnsupportedMetadata
        from coretax_l3b_native import (
            _NATIVE_CAPTURE_SECONDS, _NATIVE_REQUEST_MS, _payload, _reviewed_url,
            native_l3b_plan, native_l3b_rows, native_l3b_first_page_matches,
        )
        from coretax_portal_request import CORETAX_BROWSER_REQUEST

        # Pacing between direct page reads (API-5); mirrors the DOM path's jitter.
        _L3B_PAGE_JITTER_MS = (50, 250)
        self._cancel(check_cancel)
        self._verify_binding()
        if (not self.l3b_api_first or self._l3b_api_attempted or self._result is not None
                or self._reasons or table.page is not self._bound
                or getattr(self.context, '_spt_financial_route_policy', None) != 'service_workers_blocked'):
            diagnostics.record('corporate.l3b_native_acquisition', pages=0, status='PARTIAL',
                               l3b_native_gate='session')
            return False
        if self.observe_component_lifetime(check_cancel=check_cancel) is None:
            diagnostics.record('corporate.l3b_native_acquisition', pages=0, status='PARTIAL',
                               l3b_native_gate='initial_lifetime')
            return False
        scope = _reviewed_url(record)
        if scope is None or scope[0] != self._bound_url or record['record_id'] != self.record_id:
            diagnostics.record('corporate.l3b_native_acquisition', pages=0, status='PARTIAL',
                               l3b_native_gate='scope')
            return False
        self._l3b_api_attempted = True
        self._l3b_adopted_probe = None
        # Exact owned probe receipts: every dispatched probe attempt with its
        # outcome, so rejection is never inferred from request shape alone.
        self._l3b_probe_receipts = []
        started = time.monotonic()
        deadline = started + _NATIVE_CAPTURE_SECONDS
        pages = 0
        complete = False
        owner = None
        gate = 'table_owner'
        diag = None
        try:
            owner = table.element_handle(timeout=1000)
            if owner is None:
                return False
            guard = _L3B_GUARD_JS

            def bound():
                return _l3b_bound(self, owner, deadline, check_cancel)

            gate = 'initial_marker'
            if not bound():
                return False
            marker = owner.evaluate("t => t.closest('p-table')?.querySelector('.p-paginator-current')?.textContent")
            if not isinstance(marker, str):
                return False
            match = re.search(r'(?:dari|of)\s+([0-9]+(?:[.,][0-9]{3})*)(?![0-9.,])', marker, re.I)
            if match is None:
                return False
            total = int(re.sub(r'[^0-9]', '', match[1]))
            gate = 'initial_request'
            from coretax_l3b_native import _grid_request
            observations = _scoped_observations(self)
            grids = [item for item in observations if item['url'] == CORPORATE_L3_GRID_URL]
            if (len(grids) != 1 or grids[0]['method'] != 'POST' or grids[0]['status'] != 200
                    or grids[0]['frame_url'] != self._bound_url
                    or not _grid_request(grids[0]['request_json'], self.record_id, scope[1])):
                return False
            seed_observation, refusal = self._initialize_l3b_paginator(
                owner, grids[0], total, min(deadline, time.monotonic() + 30), check_cancel, bound)
            if refusal:
                gate = refusal
                return False
            marker = owner.evaluate("t => t.closest('p-table')?.querySelector('.p-paginator-current')?.textContent")
            spec = {'table': owner, 'route': self._bound_url, 'marker': marker, 'total': total}

            def check():
                return _l3b_guard_check(self, guard, spec, deadline, check_cancel)

            gate = 'seed_guard'
            if not check():
                return False
            gate = 'seed_structure'
            snapshot = owner.evaluate(TABLE_JS)
            if (snapshot.get('headers') != _L3_HEADERS[1]
                    or snapshot.get('footer_spans') != _L3_FOOTER_SPANS[1]
                    or len(snapshot.get('rows', [])) != min(10, total)):
                return False
            observations = _scoped_observations(self)
            gate = 'footer_request'
            footers = [item for item in observations if item['url'] == CORPORATE_L3_FOOTER_URL]
            if len(footers) != 1 or any(
                    item['method'] != 'POST' or item['status'] != 200 for item in footers):
                return False
            footer_query = {'ReturnSheetRecordId': self.record_id}
            if footers[0]['request_json'] != footer_query:
                return False
            gate = 'page_plan'
            from coretax_l3b_native import _NATIVE_PROBE_SIZES
            seed_query = seed_observation['request_json']
            plan = native_l3b_plan(seed_query, total, self.record_id, scope[1], max_pages)
            if plan is not None and self._seen + len(plan) - 1 > self._limits['responses']:
                return False
            if plan is None and not any(
                    native_l3b_plan(seed_query, total, self.record_id, scope[1], max_pages, size)
                    is not None for size in _NATIVE_PROBE_SIZES):
                # Over the page budget at 10 rows and no larger probe size fits:
                # the native path cannot enumerate this return.
                return False

            def take(url, query, method='POST', after=0, history_after=None):
                return self._l3b_take_packet(url, query, method,
                    min(deadline, time.monotonic() + _NATIVE_REQUEST_MS / 1000), check_cancel,
                    after=after, history_after=history_after)

            gate = 'seed_packet'
            seed = take(CORPORATE_L3_GRID_URL, seed_query, after=seed_observation['sequence'] - 1)
            if seed is None:
                return False
            gate = 'footer_packet'
            footer = take(CORPORATE_L3_FOOTER_URL, footer_query)
            if footer is None:
                return False
            gate = 'catalog_packet'
            catalog = self._l3b_take_catalog(min(deadline, time.monotonic() + _NATIVE_REQUEST_MS / 1000), check_cancel)
            if catalog is None:
                return False
            gate = 'clock'
            end = self._sample_clock(self._bound, check_cancel)
            if end is None or self._clock_start is None:
                return False
            clock = _capture_clock_interval({'attempt': self.attempt,
                'start_ms': self._clock_start['epoch_ms'], 'end_ms': end['epoch_ms'],
                'timezone': end['timezone']}, self.attempt)
            gate = 'catalog_projection'
            labels = _project_corporate_catalog(_payload(catalog), kind='TAX_TYPE_BY_OTHER_PARTIES',
                                               clock_interval=clock)['lookups']
            gate = 'seed_projection'
            display, seen, last_date = native_l3b_rows(seed, seed_query, total, labels, set(), None)
            source_rows = _payload(seed)['Data'] or []
            gate = 'seed_mismatch'
            if not native_l3b_first_page_matches(display, source_rows, snapshot['rows'], labels):
                return False
            gate = 'footer_mismatch'
            if not _l3b_footer_matches(footer, snapshot):
                return False
            pages = 1
            if plan is not None:
                self._report_l3b_progress(pages, len(plan))
            js = ('async (doc, spec) => {const same = ' + guard + ';'
                  'if (!same(doc,spec)) return null;'
                  'const reply = await (' + CORETAX_BROWSER_REQUEST + ')(spec);'
                  'return same(doc,spec) ? reply : null;}')

            diag = {'gate': gate, 'pages': pages, 'crossed_exception': False}
            status, gate, pages = _l3b_probe_and_tail(
                self, js=js, spec=spec, deadline=deadline, check_cancel=check_cancel,
                check=check, take=take, seed_observation=seed_observation, seed=seed,
                total=total, scope=scope, max_pages=max_pages, labels=labels, seen=seen,
                last_date=last_date, plan=plan, pages=pages, started=started, gate=gate,
                _L3B_PAGE_JITTER_MS=_L3B_PAGE_JITTER_MS, diag=diag)
            if status != 'ok':
                return False
            gate = 'final_snapshot'
            if not check() or owner.evaluate(TABLE_JS) != snapshot or not check():
                return False
            gate = 'final_lifetime'
            complete = (self.observe_component_lifetime(check_cancel=check_cancel) is not None
                        and check())
            return complete
        except _UnsupportedMetadata:
            self._cancel(check_cancel)
            return False
        finally:
            if owner is not None:
                try:
                    owner.dispose()
                except Exception:
                    # Cleanup cannot replace Stop or the original refusal.
                    # Driver exception text may contain private source values.
                    diagnostics.record('corporate.l3b_native_cleanup_failed', level='WARNING')
            helper_crossed = diag is not None and diag.get('crossed_exception')
            diagnostics.record('corporate.l3b_native_acquisition', pages=(diag['pages'] if helper_crossed else pages),
                               status='COMPLETE' if complete else 'PARTIAL',
                               l3b_native_gate='verified' if complete else (diag['gate'] if helper_crossed else gate),
                               duration_ms=(time.monotonic() - started) * 1000)

_MASA_GRID_GUARD_JS = """(doc, spec) => {
            const t=spec.table;
            const visible=e=>!!(e?.isConnected && e.getClientRects().length &&
                getComputedStyle(e).visibility==='visible');
            const wrap=spec.gridIndex===null ? null : t?.closest('ui-grid');
            const grid=(wrap || t)?.closest(spec.grid);
            const form=grid?.closest(spec.form);
            const panel=form?.closest('.p-tabview-panel');
            if(!(doc===document && location.href===spec.route &&
                 visible(t) && visible(grid) && visible(form) && visible(panel) &&
                 document.querySelectorAll(spec.form).length===1 &&
                 form.querySelectorAll(spec.grid).length===1 &&
                 [...form.querySelectorAll('table')].filter(visible).length===spec.tableCount &&
                 [...t.querySelectorAll('table')].filter(visible).length===1 &&
                 t.closest(spec.form)===form)) return false;
            if(spec.gridIndex!==null){
                const grids=grid.querySelectorAll('ui-grid');
                if(!(visible(wrap) && form.querySelectorAll('ui-grid').length===spec.tableCount &&
                    grids.length===spec.tableCount && grids[spec.gridIndex]===wrap &&
                    wrap.querySelectorAll('p-table').length===1 && wrap.querySelector('p-table')===t)) return false;
            } else if(!(grid.querySelectorAll('p-table').length===1 && grid.querySelector('p-table')===t)) return false;
            if(navigator.language!=='id-ID') return 'locale';
            if(Intl.DateTimeFormat().resolvedOptions().timeZone!=='Asia/Jakarta') return 'timezone';
            return true;
        }"""

_MASA_MARKER_JS = ('(doc, spec) => {const same = ' + _MASA_GRID_GUARD_JS + ';'
                   'if (same(doc, spec) !== true) return null;'
                   'const markers = spec.table.querySelectorAll(".p-paginator-current");'
                   'return markers.length === 1 ? (markers[0].textContent || "") : null;}')


def _masa_grid_page_total(q, raw, expected=None):
    from coretax_corporate_projection import _active_grid_payload
    from coretax_json import (
        _UnsupportedMetadata, _corporate_integer, _corporate_json, _envelope_declared_total,
    )
    from coretax_l3b_native import _payload

    declared = _envelope_declared_total(_corporate_json(raw))
    if expected is not None and declared is not None and declared != expected:
        raise JsonSafetyError('Direct Masa grid source total changed within one query')
    payload = _payload(raw)
    if not _active_grid_payload(payload):
        raise _UnsupportedMetadata('unsupported_direct_masa_grid_payload')
    n = _corporate_integer(payload['TotalRecords'])
    if expected is not None and n != expected:
        raise JsonSafetyError('Direct Masa grid source total changed within one query')
    data = payload['Data']
    if (not 0 <= n <= 100000 or not isinstance(data, list)
            or any(not isinstance(row, dict) for row in data)
            or q['First'] >= max(n, 1)
            or len(data) != min(q['Rows'], n - q['First'])):
        raise _UnsupportedMetadata('unsupported_direct_masa_grid_cardinality')
    return n


def _masa_plan(capture, seed, total, page_size, max_pages, *, extra=0):
    offsets = range(0, max(total, 1), page_size)
    if (type(max_pages) is not int or not 1 <= len(offsets) <= min(max_pages, 1000)
            or capture._seen + len(offsets) - 1 + extra > capture._limits['responses']):
        return None
    return [{**seed, 'First': first, 'Rows': page_size} for first in offsets]


def _masa_probe_query(seed, record_id, total, *, endpoint, ppn_normal_vat=False):
    base = ORIGIN + '/returnsheet/api/'
    if not isinstance(endpoint, str) or not endpoint.endswith('-grid'):
        return None
    if ppn_normal_vat:
        if not endpoint.startswith(base + 'loadndvat/'):
            return None
    elif endpoint.startswith(base + 'loadwtr/'):
        pass
    elif endpoint.startswith(base + 'loadarticle2126/'):
        from coretax_pph21_json_bindings import GRID_COLUMNS

        suffix = endpoint[len(base + 'loadarticle2126/'):-len('-grid')]
        if suffix not in GRID_COLUMNS:
            return None
    else:
        return None
    if (seed.get('First') != 0
            or seed.get('Rows') != 10
            or type(total) is not int
            or total <= seed.get('Rows', 0)):
        return None
    return _masa_reviewed_grid_query(
        {**seed, 'Rows': _MASA_PROBE_PAGE_SIZE}, record_id,
        ppn_normal_vat=ppn_normal_vat)


def _masa_probe_sequence(capture, endpoint, query, after):
    return _grid_probe_sequence(capture, endpoint, query, after)


def _masa_exact_match(left, right):
    return _grid_exact_match(left, right)


def _masa_probe_matches(raw, seed_raw, query, total):
    from coretax_json import _UnsupportedMetadata
    from coretax_l3b_native import _payload

    try:
        _masa_grid_page_total(query, raw, total)
        probe_rows = _payload(raw)['Data']
        seed_rows = _payload(seed_raw)['Data']
    except _UnsupportedMetadata:
        return False
    return (isinstance(seed_rows, list) and len(probe_rows) >= len(seed_rows)
            and all(_masa_exact_match(probe_rows[index], seed_rows[index])
                    for index in range(len(seed_rows))))


def _masa_probe(capture, endpoint, query, seed_raw, total, spec, bound,
                guarded_evaluate, deadline, check_cancel, set_gate):
    from coretax_portal_request import CORETAX_BROWSER_REQUEST, CORETAX_SESSION_PREFIX

    js = ('async (doc, spec) => {const same = ' + _MASA_GRID_GUARD_JS + ';'
          'if (same(doc, spec) !== true) return null;'
          'const reply = await (' + CORETAX_BROWSER_REQUEST + ')(spec);'
          'return same(doc, spec) === true ? reply : null;}')
    set_gate('page_size_probe')
    if not bound():
        return 'stop', None
    before = capture._seen
    remaining = int((deadline - time.monotonic()) * 1000)
    if remaining <= 0:
        set_gate('budget')
        return 'stop', None
    reply = guarded_evaluate(js, {**spec, 'origin': ORIGIN, 'method': 'POST',
        'path': urlparse(endpoint).path, 'body': query, 'rawResponse': True,
        'tokenPrefix': CORETAX_SESSION_PREFIX,
        'timeoutMs': min(8000, remaining), 'maxChars': 4 * 1024 * 1024})
    capture._cancel(check_cancel)
    if isinstance(reply, dict) and reply.get('status') in (401, 403):
        set_gate('page_auth')
        capture._reason('authorization-rejected')
        return 'stop', None
    if (not bound() or not isinstance(reply, dict) or reply.get('status') != 200
            or not isinstance(reply.get('raw'), str)):
        return 'stop', None
    packet = capture._l3b_take_packet(endpoint, query, 'POST',
        min(deadline, time.monotonic() + 8), check_cancel, after=before)
    if packet is None:
        if time.monotonic() >= deadline:
            set_gate('budget')
        return 'stop', None
    if packet != reply['raw'].encode('utf-8'):
        raise JsonSafetyError('Direct Masa grid response contradicts original bytes')
    if _masa_probe_matches(packet, seed_raw, query, total):
        return 'adopted', None
    sequence = _masa_probe_sequence(capture, endpoint, query, before)
    return ('rejected', sequence) if sequence is not None else ('stop', None)


def _masa_prepare_plan(capture, endpoint, seed, seed_raw, total, max_pages,
                       ppn_normal_vat, record_id, initial_sequence, spec, bound,
                       guarded_evaluate, deadline, check_cancel, set_gate):
    seed_plan = _masa_plan(capture, seed, total, seed['Rows'], max_pages)
    if seed_plan is None:
        return None
    seed_size = seed['Rows']
    probe_query = _masa_probe_query(
        seed, record_id, total, endpoint=endpoint, ppn_normal_vat=ppn_normal_vat)
    if (probe_query is None
            or _masa_plan(capture, seed, total, seed['Rows'], max_pages, extra=1) is None):
        return seed, seed_plan, seed_plan, (seed_size, seed_size, 'skipped')
    # A larger-page plan has fewer pages than the verified seed plan, so the
    # seed-plan headroom check above also guarantees this plan fits.
    probe_plan = _masa_plan(
        capture, probe_query, total, _MASA_PROBE_PAGE_SIZE, max_pages, extra=1)
    outcome, sequence = _masa_probe(
        capture, endpoint, probe_query, seed_raw, total, spec, bound,
        guarded_evaluate, deadline, check_cancel, set_gate)
    if outcome == 'stop':
        return None, None, None, (seed_size, seed_size, 'stopped')
    if outcome == 'adopted':
        capture._masa_ignored_pages.setdefault(endpoint, set()).add(initial_sequence)
        return probe_query, probe_plan, [seed, *probe_plan], (
            seed_size, _MASA_PROBE_PAGE_SIZE, 'adopted')
    if sequence is None:
        return None
    capture._masa_ignored_pages.setdefault(endpoint, set()).add(sequence)
    return seed, seed_plan, [seed, probe_query, *seed_plan[1:]], (
        seed_size, seed_size, 'rejected')


def _masa_page_progress_reporter(capture, role_token):
    return lambda pages, planned: capture.report_masa_grid_progress(role_token, pages, planned)


def _masa_emit_page_progress(capture, check_cancel, deadline, report_progress, pages, planned):
    capture._cancel(check_cancel)
    if time.monotonic() >= deadline or not callable(report_progress):
        return
    report_progress(pages, planned)


def _masa_wait_marker(capture, guarded_evaluate, spec, total, deadline, check_cancel, set_gate):
    from coretax_json import _paginator_total

    marker_deadline = min(deadline, time.monotonic() + 1)
    while True:
        capture._cancel(check_cancel)
        capture._verify_binding()
        if capture._reasons:
            return False
        if time.monotonic() >= deadline:
            set_gate('budget')
            return False
        marker_text = guarded_evaluate(_MASA_MARKER_JS, spec)
        capture._cancel(check_cancel)
        capture._verify_binding()
        if not isinstance(marker_text, str) or capture._reasons:
            return False
        if _paginator_total(marker_text) == total:
            return True
        if time.monotonic() >= marker_deadline:
            return False
        capture._bound.wait_for_timeout(min(50, max(1, (marker_deadline - time.monotonic()) * 1000)))


def _masa_fetch_pages(capture, endpoint, queries, seed, spec, total, bound,
                      guarded_evaluate, deadline, check_cancel, set_gate, set_pages,
                      report_progress=None):
    from coretax_portal_request import CORETAX_BROWSER_REQUEST, CORETAX_SESSION_PREFIX

    pages = 1
    js = ('async (doc, spec) => {const same = ' + _MASA_GRID_GUARD_JS + ';'
          'if (same(doc, spec) !== true) return null;'
          'const reply = await (' + CORETAX_BROWSER_REQUEST + ')(spec);'
          'return same(doc, spec) === true ? reply : null;}')
    for q in queries:
        if q == seed:
            continue  # Retain original seed exactly once, even when it was not offset zero.
        set_gate('page_guard')
        if not bound():
            return False, pages
        before = capture._seen
        remaining = int((deadline - time.monotonic()) * 1000)
        if remaining <= 0:
            set_gate('budget')
            return False, pages
        set_gate('page_transport')
        reply = guarded_evaluate(js, {**spec, 'origin': ORIGIN,
            'method': 'POST', 'path': urlparse(endpoint).path, 'body': q,
            'rawResponse': True, 'tokenPrefix': CORETAX_SESSION_PREFIX,
            'timeoutMs': min(8000, remaining), 'maxChars': 4 * 1024 * 1024})
        capture._cancel(check_cancel)
        if isinstance(reply, dict) and reply.get('status') in (401, 403):
            set_gate('page_auth')
            capture._reason('authorization-rejected')
            return False, pages
        if (not bound() or not isinstance(reply, dict) or reply.get('status') != 200
                or not isinstance(reply.get('raw'), str)):
            return False, pages
        set_gate('page_packet')
        packet = capture._l3b_take_packet(endpoint, q, 'POST',
            min(deadline, time.monotonic() + 8), check_cancel, after=before)
        if packet is None:
            if time.monotonic() >= deadline:
                set_gate('budget')
            return False, pages
        if packet != reply['raw'].encode('utf-8'):
            raise JsonSafetyError('Direct Masa grid response contradicts original bytes')
        set_gate('page_payload')
        _masa_grid_page_total(q, packet, total)
        pages += 1
        set_pages(pages)
        _masa_emit_page_progress(
            capture, check_cancel, deadline, report_progress, pages, len(queries))
    return True, pages


def _masa_replacement_admitted(failed_sequences, replacement_sequence, *,
                              reacquire_attempted, recorded_replacement):
    return (
        reacquire_attempted
        and recorded_replacement == replacement_sequence
        and all(replacement_sequence > failed_sequence
                for failed_sequence in failed_sequences)
    )


def _masa_recovery_state(capture, endpoint):
    failed_sequences = getattr(capture, '_masa_failed_seeds', {}).get(endpoint, set())
    recorded_replacement = getattr(capture, '_masa_reacquired_sequences', {}).get(endpoint)
    reacquire_attempted = endpoint in getattr(
        capture, '_masa_seed_reacquire_attempted', set())
    reentry_begun = reacquire_attempted or recorded_replacement is not None
    recovery_floor = (recorded_replacement
                      if failed_sequences and recorded_replacement is not None else None)
    return (failed_sequences, recorded_replacement, reacquire_attempted,
            reentry_begun, recovery_floor)


def _masa_raise_if_wrong_record(query, record_id):
    if (isinstance(query, dict) and 'ReturnSheetRecordId' in query and (
            type(query['ReturnSheetRecordId']) is not str
            or query['ReturnSheetRecordId'] != record_id)):
        raise JsonSafetyError('Observed direct Masa grid belongs to a different selected return')


def _masa_valid_initial_query(initial, bound_url, record_id):
    query = initial['request_json']
    _masa_raise_if_wrong_record(query, record_id)
    return (isinstance(query, dict)
            and initial['method'] == 'POST'
            and initial['frame_url'] == bound_url
            and initial['status'] in (None, 200))


def _select_masa_initial_seed(capture, endpoint, record_id):
    (failed_sequences, recorded_replacement, reacquire_attempted,
     reentry_begun, recovery_floor) = _masa_recovery_state(capture, endpoint)
    observations = [item for item in _scoped_observations(capture)
                    if item['url'] == endpoint
                    and item['sequence'] not in failed_sequences]
    if recovery_floor is not None:
        observations = [item for item in observations
                        if item['sequence'] >= recovery_floor]
    if len(observations) != 1:
        return False, 'initial_request', None, None, failed_sequences, recovery_floor
    initial = observations[0]
    if not _masa_valid_initial_query(initial, capture._bound_url, record_id):
        return False, 'initial_request', None, None, failed_sequences, recovery_floor
    if failed_sequences and not _masa_replacement_admitted(
            failed_sequences, initial['sequence'],
            reacquire_attempted=reacquire_attempted,
            recorded_replacement=recorded_replacement):
        if not reentry_begun:
            # Ordinary first acquire: the observer owns one tab
            # re-entry/reacquire attempt after this refusal.
            return False, 'initial_request', None, None, failed_sequences, recovery_floor
        capture._reason('request-failed')
        return False, 'recovery_ownership', None, None, failed_sequences, recovery_floor
    return True, 'initial_query', initial, initial['request_json'], failed_sequences, recovery_floor


def _masa_grid_fingerprint(item):
    return json.dumps([item['method'], item['frame_url'], item['status'],
                       item['request_json']], sort_keys=True)


def _masa_inventory_matches(capture, endpoint, queries, failed_sequences, recovery_floor):
    observations = _scoped_observations(capture)
    if recovery_floor is not None:
        observations = [item for item in observations
                        if item['sequence'] >= recovery_floor]
    actual = [_masa_grid_fingerprint(item) for item in observations
              if item['url'] == endpoint
              and item['sequence'] not in failed_sequences]
    expected = [json.dumps(['POST', capture._bound_url, 200, q], sort_keys=True)
                for q in queries]
    return sorted(actual) == sorted(expected)


def _masa_recovery_consumption(capture, endpoint, replacement_sequence, failed_sequences):
    if not failed_sequences:
        return True, None
    recorded_replacement = getattr(capture, '_masa_reacquired_sequences', {}).get(endpoint)
    reacquire_attempted = endpoint in getattr(
        capture, '_masa_seed_reacquire_attempted', set())
    if not _masa_replacement_admitted(
            failed_sequences, replacement_sequence,
            reacquire_attempted=reacquire_attempted,
            recorded_replacement=recorded_replacement):
        capture._reason('request-failed')
        return False, 'recovery_ownership'
    consumed_seeds = getattr(capture, '_masa_consumed_seeds', None)
    if consumed_seeds is not None:
        consumed_seeds.setdefault(endpoint, set()).update(failed_sequences)
    return True, None


class _MasaSeedMixin:
    """Failed natural Masa grid seed quarantine/reacquire; no state of its own."""

    def masa_failed_seed_sequences(self, endpoint):
        return set(getattr(self, '_masa_failed_seeds', {}).get(endpoint, ()))

    def masa_ignored_page_sequences(self, endpoint):
        return set(getattr(self, '_masa_ignored_pages', {}).get(endpoint, ()))

    def masa_seed_reacquire_pending(self, endpoint):
        return bool(self.masa_failed_seed_sequences(endpoint)
                    and endpoint not in getattr(self, '_masa_seed_reacquire_attempted', set())
                    and endpoint not in getattr(self, '_masa_consumed_seeds', {})
                    and endpoint not in getattr(self, '_masa_completed_endpoints', set())
                    and not self._reasons and self._result is None)

    def begin_masa_seed_reacquire(self, endpoint):
        attempted = getattr(self, '_masa_seed_reacquire_attempted', None)
        if attempted is None or not self.masa_seed_reacquire_pending(endpoint):
            return False
        if endpoint in attempted:
            return False
        attempted.add(endpoint)
        return True

    def wait_masa_seed(self, endpoint, *, after_sequence, deadline, check_cancel=None):
        # Wait for one fresh natural portal seed after tab re-entry. Failed
        # quarantined observations never qualify; no request is synthesized.
        failed = self.masa_failed_seed_sequences(endpoint)
        while True:
            if time.monotonic() >= deadline:
                return False
            self._cancel(check_cancel)
            self._verify_binding()
            if self._reasons:
                return False
            fresh = [item for item in _scoped_observations(self)
                     if item['url'] == endpoint and item['method'] == 'POST'
                     and item['sequence'] > after_sequence
                     and item['sequence'] not in failed
                     and item['status'] == 200]
            if fresh:
                if time.monotonic() >= deadline:
                    return False
                self._masa_reacquired_sequences[endpoint] = min(item['sequence'] for item in fresh)
                return True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            sleep_ms = 100 if remaining == float('inf') else min(
                100, max(1, int(remaining * 1000)))
            self._bound.wait_for_timeout(sleep_ms)

    def _record_unconsumed_masa_seeds(self):
        for endpoint, sequences in getattr(self, '_masa_failed_seeds', {}).items():
            consumed = getattr(self, '_masa_consumed_seeds', {}).get(endpoint, set())
            if any(sequence not in consumed for sequence in sequences):
                self._reason('request-failed')

    def _note_masa_direct_attempt(self, endpoint):
        attempted = getattr(self, '_masa_direct_attempted', None)
        if attempted is not None:
            attempted.add(endpoint)

    def masa_direct_summary(self):
        if not getattr(self, 'masa_api_first', False):
            return None
        failed = getattr(self, '_masa_failed_seeds', {})
        pages = getattr(self, '_masa_direct_attempt_pages', {})
        totals = getattr(self, '_masa_direct_attempt_totals', {})
        return {
            'enabled': True,
            'last_gate': getattr(self, '_masa_last_gate', None),
            'attempted_endpoints': len(getattr(self, '_masa_direct_attempted', set())),
            'quarantined_endpoints': len(failed),
            'quarantine_reason': 'seed_failed' if failed else None,
            'reacquire_attempted_endpoints': len(getattr(self, '_masa_seed_reacquire_attempted', set())),
            'reacquired_endpoints': len(getattr(self, '_masa_reacquired_sequences', {})),
            'completed_endpoints': len(getattr(self, '_masa_completed_endpoints', set())),
            'pages': sum(pages.values()),
            'total': sum(totals.values()),
        }

    def _attach_masa_direct_summary(self, result):
        masa_direct = self.masa_direct_summary()
        if masa_direct is not None:
            result['masa_direct'] = masa_direct


def _masa_primary_body(tax, record_id):
    if tax == 'PPN':
        return {'RecordId': record_id, 'OnManualClick': False}
    if tax == 'PPh Unifikasi':
        return {'RecordId': record_id}
    if tax == 'PPh Pasal 21/26':
        return {'RecordId': record_id, 'onManualClick': False}
    return None


def _masa_single_role(tax, endpoint, body, identity, record_id):
    """Exact reviewed single-request binding, or None (refuse before dispatch)."""
    if not isinstance(body, dict) or type(body.get(identity)) is not str:
        return None
    if body.get(identity) != record_id:
        return None
    primary = _MASA_PRIMARY_ROLES.get(tax)
    if primary is not None and endpoint == primary[0] and identity == primary[1]:
        expected = _masa_primary_body(tax, record_id)
        if body == expected and all(
                type(body[key]) is bool for key in expected if isinstance(expected[key], bool)):
            return 'primary'
        return None
    if (tax == 'PPN' and endpoint == _MASA_PPN_FOOTER_ENDPOINT
            and identity == 'ReturnSheetRecordId'
            and body.get('IsNormalVAT') is True
            and body == {'ReturnSheetRecordId': record_id, 'IsNormalVAT': True}):
        return 'footer'
    if (tax == 'PPh Pasal 21/26' and endpoint == _MASA_BRANCH_SUMMARY_ENDPOINT
            and identity == 'ReturnSheetRecordId'
            and body == {'ReturnSheetRecordId': record_id}):
        return 'branch_summary'
    return None


def _masa_single_dispatch_mixin(capture, endpoint, body, check_cancel, deadline, before):
    from coretax_portal_request import CORETAX_BROWSER_REQUEST, CORETAX_SESSION_PREFIX

    remaining = int((deadline - time.monotonic()) * 1000)
    if remaining <= 0:
        return None, 'budget'
    js = ('async (doc, spec) => {'
          'if (!(doc === document && location.href === spec.documentUrl)) return null;'
          'const reply = await (' + CORETAX_BROWSER_REQUEST + ')(spec);'
          'return doc === document && location.href === spec.documentUrl ? reply : null;}')
    reply = capture._masa_document.evaluate(js, {
        'documentUrl': capture._bound_url, 'origin': ORIGIN, 'method': 'POST',
        'path': urlparse(endpoint).path, 'body': body, 'rawResponse': True,
        'tokenPrefix': CORETAX_SESSION_PREFIX,
        'timeoutMs': min(8000, remaining), 'maxChars': 4 * 1024 * 1024})
    capture._cancel(check_cancel)
    capture._verify_binding()
    if isinstance(reply, dict) and reply.get('status') in (401, 403):
        capture._reason('authorization-rejected')
        return None, 'page_auth'
    if not isinstance(reply, dict) or reply.get('status') != 200 or not isinstance(reply.get('raw'), str):
        return None, 'transport'
    packet = capture._l3b_take_packet(endpoint, body, 'POST',
                                       min(deadline, time.monotonic() + 8),
                                       check_cancel, after=before)
    if packet is None:
        return None, 'budget' if time.monotonic() >= deadline else 'packet'
    if packet != reply['raw'].encode('utf-8'):
        raise JsonSafetyError('Direct Masa single response contradicts original bytes')
    return packet, 'verified'


class _MasaSingleMixin:
    """One reviewed single-request POST; no instance state of its own."""

    def acquire_masa_single(self, endpoint, body, identity, check_cancel, deadline):
        """Dispatch one reviewed single-request read; custody comes from observer.

        Returns True only when exactly one finished 200 packet for the exact
        body was observed with byte-identical bytes. Missing packet, auth
        refusal or budget exhaustion returns False (whole-record fallback).
        Identity contradictions and Stop stay fatal through _verify_binding.
        """
        from playwright.sync_api import Error as PlaywrightError

        gate, started = 'session', time.monotonic()
        self._cancel(check_cancel)
        try:
            self._verify_binding()
            if (not self.masa_api_first or self._result is not None or self._reasons
                    or self._masa_document is None
                    or getattr(self.context, '_spt_financial_route_policy', None) != 'service_workers_blocked'):
                return False
            role = _masa_single_role(
                getattr(self, '_masa_tax', None), endpoint, body, identity, self.record_id)
            if role is None:
                gate = 'endpoint_role'
                return False
            gate = 'guard'
            doc_ok = self._masa_document.evaluate(
                '(doc, spec) => doc === document && location.href === spec.route'
                ' && navigator.language === "id-ID"'
                ' && Intl.DateTimeFormat().resolvedOptions().timeZone === "Asia/Jakarta"',
                {'route': self._bound_url})
            self._cancel(check_cancel)
            self._verify_binding()
            if doc_ok is not True or self._reasons:
                gate = 'guard'
                return False
            # A natural request may have landed during the guard evaluation;
            # recheck absence immediately before dispatch so it is never duplicated.
            if any(item.get('url') == endpoint
                   for item in _scoped_observations(self)):
                gate = 'initial_request'
                return False
            gate = 'transport'
            packet, gate = _masa_single_dispatch_mixin(
                self, endpoint, body, check_cancel, deadline, self._seen)
            return packet is not None
        except PlaywrightError:
            gate = 'driver_error'
            self._cancel(check_cancel)
            self._verify_binding()
            return False
        finally:
            self._masa_last_gate = gate
            diagnostics.record(
                'masa.direct_single_acquisition',
                status='COMPLETE' if gate == 'verified' else 'PARTIAL',
                masa_direct_gate=gate,
                masa_direct_role={'PPN': 'ppn', 'PPh Unifikasi': 'unifikasi',
                                  'PPh Pasal 21/26': 'pph21'}.get(
                                      getattr(self, '_masa_tax', None), 'unresolved'),
                duration_ms=(time.monotonic() - started) * 1000)


def _masa_grid_admission(capture, table, record, endpoint, role):
    """Return the first admission gate that refuses, or None when admitted."""
    if role is None:
        return 'endpoint_role'
    if not capture.masa_api_first:
        return 'family_opt_in'
    if capture._result is not None or capture._reasons:
        return 'session'
    capture._note_masa_direct_attempt(endpoint)
    if record['record_id'] != capture.record_id:
        return 'record_identity'
    if table.page is not capture._bound:
        return 'binding'
    if capture._masa_document is None:
        return 'document'
    if getattr(capture.context, '_spt_financial_route_policy', None) != 'service_workers_blocked':
        return 'route_policy'
    return None


def _masa_record_direct_result(capture, endpoint, pages, total):
    attempt_pages = getattr(capture, '_masa_direct_attempt_pages', None)
    if attempt_pages is not None:
        attempt_pages[endpoint] = pages
    attempt_totals = getattr(capture, '_masa_direct_attempt_totals', None)
    if type(total) is int and attempt_totals is not None:
        attempt_totals[endpoint] = total


class _MasaGridMixin:
    """Cohesive DetailJsonCapture behavior; no instance state of its own."""

    def acquire_masa_grid(self, table, record, endpoint, max_pages, check_cancel, deadline):
        """Acquire missing Masa/PPh21 grid pages from one admitted natural seed.

        Never change a paginator, invent a query or mix partial sources. The
        existing _pages() and native projection/replay contracts still consume
        only the held original observed packets.
        """
        from playwright.sync_api import Error as PlaywrightError
        from coretax_json import _UnsupportedMetadata

        tax = (record.get('meta', {}).get('Jenis Pajak')
               if isinstance(record, dict) and isinstance(record.get('meta'), dict) else None)
        role = _masa_grid_roles().get((tax, endpoint))
        role_event = role[5] if role is not None else None
        role_token = {'masa.ppn_direct_acquisition': 'ppn',
                      'masa.unifikasi_direct_acquisition': 'unifikasi',
                      'pph21.direct_acquisition': 'pph21'}.get(role_event, 'unresolved')
        event_name = role_event if role_event is not None else 'masa.direct_acquisition_refused'
        owner, complete, pages, total, gate = None, False, 0, None, 'session'
        page_size = (None, None, None)
        stale_document = False
        started = time.monotonic()
        self._cancel(check_cancel)
        try:
            self._verify_binding()
            refused = _masa_grid_admission(self, table, record, endpoint, role)
            if refused is not None:
                gate = refused
                return False
            gate = 'owner'
            owner = table.element_handle(timeout=1000)
            if owner is None:
                return False
            form_selector, grid_selector, table_count, grid_index, _, _ = role
            guard = _MASA_GRID_GUARD_JS
            spec = {'table': owner, 'form': form_selector, 'grid': grid_selector,
                    'tableCount': table_count, 'gridIndex': grid_index, 'route': self._bound_url}

            def guarded_evaluate(script, arg):
                nonlocal stale_document
                try:
                    return self._masa_document.evaluate(script, arg)
                except PlaywrightError:
                    stale_document = True
                    raise

            def bound():
                nonlocal gate
                self._cancel(check_cancel)
                self._verify_binding()
                if self._reasons:
                    return False
                if time.monotonic() >= deadline:
                    gate = 'budget'
                    return False
                ok = guarded_evaluate(guard, spec)
                self._cancel(check_cancel)
                self._verify_binding()
                if ok is True:
                    if not self._reasons and time.monotonic() < deadline:
                        return True
                    if time.monotonic() >= deadline:
                        gate = 'budget'
                    return False
                if ok in ('locale', 'timezone'):
                    gate = ok
                return False

            def set_gate(value):
                nonlocal gate
                gate = value

            def set_pages(value):
                nonlocal pages
                pages = value

            gate = 'guard'
            if not bound():
                return False
            gate = 'initial_request'
            (seed_ok, seed_gate, initial, query, failed_sequences,
             recovery_floor) = _select_masa_initial_seed(self, endpoint, self.record_id)
            if not seed_ok:
                gate = seed_gate
                return False
            gate = seed_gate
            ppn_normal_vat = tax == 'PPN' and '/returnsheet/api/loadndvat/' in endpoint
            seed = _masa_reviewed_grid_query(
                query, self.record_id, ppn_normal_vat=ppn_normal_vat)
            gate = 'initial_packet'
            raw = self._l3b_take_packet(endpoint, seed, 'POST',
                min(deadline, time.monotonic() + 8), check_cancel, after=initial['sequence'] - 1)
            if raw is None:
                if time.monotonic() >= deadline:
                    gate = 'budget'
                return False
            if not bound():
                return False
            gate = 'initial_payload'
            total = _masa_grid_page_total(seed, raw)
            gate = 'marker_total'
            if not _masa_wait_marker(self, guarded_evaluate, spec, total, deadline, check_cancel, set_gate):
                return False
            gate = 'page_plan'
            plan_result = _masa_prepare_plan(
                self, endpoint, seed, raw, total, max_pages, ppn_normal_vat, self.record_id,
                initial['sequence'], spec, bound, guarded_evaluate, deadline, check_cancel,
                set_gate)
            if plan_result is None:
                return False
            first_page, queries, expected_queries, page_size = plan_result
            if first_page is None:
                return False
            pages = 1
            page_total = len(queries)
            report_page_progress = _masa_page_progress_reporter(self, role_token)
            _masa_emit_page_progress(
                self, check_cancel, deadline, report_page_progress, pages, page_total)
            dispatch_depth = getattr(self, '_masa_dispatch_active', 0)
            self._masa_dispatch_active = dispatch_depth + 1
            try:
                ok, pages = _masa_fetch_pages(
                    self, endpoint, queries, first_page, spec, total, bound, guarded_evaluate,
                    deadline, check_cancel, set_gate, set_pages, report_page_progress)
            finally:
                self._masa_dispatch_active = dispatch_depth
            if not ok:
                return False
            gate = 'final_guard'
            if not bound():
                return False
            gate = 'request_inventory'
            if not _masa_inventory_matches(
                    self, endpoint, expected_queries, failed_sequences, recovery_floor):
                return False
            recovery_ok, recovery_gate = _masa_recovery_consumption(
                self, endpoint, initial['sequence'], failed_sequences)
            if not recovery_ok:
                gate = recovery_gate
                return False
            completed_endpoints = getattr(self, '_masa_completed_endpoints', None)
            if completed_endpoints is not None:
                completed_endpoints.add(endpoint)
            gate = 'verified'
            complete = True
            return True
        except _UnsupportedMetadata:
            self._cancel(check_cancel)
            return False
        except PlaywrightError:
            gate = 'stale_document' if stale_document else 'driver_error'
            self._cancel(check_cancel)
            self._verify_binding()
            return False
        finally:
            self._masa_last_gate = gate
            _masa_record_direct_result(self, endpoint, pages, total)
            if owner is not None:
                try:
                    owner.dispose()
                except Exception:
                    diagnostics.record('masa.direct_grid_cleanup_failed', level='WARNING')
            diagnostics.record(
                event_name,
                table_ordinal=role[4] if role is not None else None,
                status='COMPLETE' if complete else 'PARTIAL',
                masa_direct_gate=gate,
                masa_direct_role=role_token,
                pages=pages, total=total,
                masa_seed_page_size=page_size[0], masa_final_page_size=page_size[1],
                masa_page_size_probe=page_size[2],
                duration_ms=(time.monotonic() - started) * 1000)

class DetailJsonCapture(_CaptureBindingMixin, _ComponentLifetimeMixin, _L7L10BLifetimeMixin, _L10CLifetimeMixin, _ReferenceProvidersMixin, _CorporateCatalogMixin, _CaptureSealingMixin, _CaptureManifestMixin, _RequestEventsMixin, _CaptureCustodyMixin, _L9GroupMixin, _ReviewedGridMixin, _L3bPacketMixin, _L3bPaginatorMixin, _L3bPagesMixin, _MasaGridMixin, _MasaSingleMixin, _MasaSeedMixin):
    """Enter before inspected View; bind only its verified page, then drain."""

    def __init__(self, context, page, record, scope, folder, *, ordinal=1, check_cancel=None,
                 l3b_api_first=False, masa_api_first=False, on_attachment_progress=None):
        if (not isinstance(scope, (list, tuple)) or len(scope) != 3
                or not isinstance(scope[0], str) or not re.fullmatch(r'[0-9]{16}', scope[0])
                or type(scope[1]) is not int or not 1900 <= scope[1] <= 2100
                or scope[2] not in ('period', 'submission')):
            raise JsonSafetyError('Invalid private capture scope; values are not normalized')
        if type(ordinal) is not int or ordinal < 1:
            raise JsonSafetyError('Private capture ordinal must be a positive integer')
        if (not isinstance(record, dict) or not isinstance(record.get('record_id'), str)
                or not record['record_id'] or record['record_id'] != record['record_id'].strip()
                or '/' in record['record_id'] or '\\' in record['record_id']):
            raise JsonSafetyError('Missing literal selected record identity')
        source = record.get('list_url')
        if not _safe_url(source):
            raise JsonSafetyError('Private capture source is not authorized')
        match = re.fullmatch(r'/returnsheets/id-ID/[^/]*returnsheets/([^/]+)/?', urlparse(source).path)
        if not match or page.context is not context:
            raise JsonSafetyError('Private capture taxpayer or browser context is unverified')
        root = Path(folder)
        if '..' in root.parts:
            raise JsonSafetyError('Private capture path contains parent traversal')
        self.context = context
        self.page = page
        self.folder = root.absolute()
        self.scope = list(scope)
        self.record_id = record['record_id']
        meta = record.get('meta')
        tax = meta.get('Jenis Pajak') if isinstance(meta, dict) else None
        fields = record.get('source_fields', {})
        corporate = (tax == 'PPh Badan' and isinstance(fields, dict)
                     and fields.get('TaxTypeCode') == 'ICT_RCIT'
                     and fields.get('ReturnSheetTypeCode') == 'ICT_RCITR')
        self._reference_urls = (PPH21_REFERENCE_URLS if tax == 'PPh Pasal 21/26' else
                                (UNIFIKASI_REFERENCE_URL,) if tax == 'PPh Unifikasi' else
                                tuple(CORPORATE_REFERENCE_REQUESTS) if corporate else ())
        self.source_url = source
        self.taxpayer_id = match.group(1)
        self.ordinal = ordinal
        self.check_cancel = check_cancel
        self.attempt = uuid4().hex
        self._relative = Path('returns', 'json', f'{ordinal:04d}', self.attempt)
        self._guard = DirectoryGuard()
        self._listeners = []
        self._requests = {}
        self._observations = []
        self._active = False
        self._bound = None
        self._bound_url = None
        self._seen = 0
        self._read_bytes = 0
        self._responses = []
        self._reasons = []
        self._result = None
        self._manifest_hash = None
        self._clock_start = None
        self._reference_providers = None
        self._reference_providers_attempted = False
        self._catalog_acquisition_attempts = set()
        self._l4_dispatch_boundaries = {}
        self._l4_successful_envelopes = set()
        self._l10a_dispatch_boundaries = {}
        self._l10a_successful_envelopes = set()
        self._induk_rate_dispatch_boundaries = {}
        self._induk_rate_successful_envelopes = set()
        self._corporate = corporate
        self.l3b_api_first = l3b_api_first is True and corporate
        self._l3b_api_attempted = False
        self._l3b_api_progress_reported = False
        self._reviewed_grid_progress_label = None
        self._reviewed_grid_progress_reported = False
        self._reviewed_grid_fallback_reported = False
        self._corporate_last_progress_family = None
        self.on_attachment_progress = on_attachment_progress
        self.masa_api_first = tax in _masa_api_families(masa_api_first)
        self._masa_tax = tax if self.masa_api_first else None
        self._masa_document = None
        self._masa_last_gate = None
        self._masa_direct_attempted = set()
        self._masa_direct_attempt_pages = {}
        self._masa_direct_attempt_totals = {}
        self._masa_failed_seeds = {}
        self._masa_ignored_pages = {}
        self._direct_ignored_pages = {}
        self._masa_seed_reacquire_attempted = set()
        self._masa_consumed_seeds = {}
        self._masa_completed_endpoints = set()
        self._masa_direct_sequences = {}
        self._masa_reacquired_sequences = {}
        self._masa_dispatch_active = 0
        self._masa_progress_label = None
        self._masa_progress_reported = False
        self._masa_fallback_reported = False
        self.l9_verified_totals = {}
        self._view_called = False
        self._component_document = None
        self._component_listener = None
        self._component_transitions = 0
        self._component_target = None
        self._component_invalid = False
        self._component_observed = False
        self._component_started = False
        self._l8_history = None
        self._l8_requested = False
        self._l8_refusal = None
        self._l7_history = None
        self._l7_requested = False
        self._l7_unavailable = False
        self._l10b_history = None
        self._l10b_requested = False
        self._l10b_unavailable = False
        self._l10c_history = None
        self._l10c_requested = False
        self._l10c_offered = False
        self._l10c_unavailable = False
        self._l10c_bind_reason = None
        self._l10c_state_reason = None
        self._l10c_unavailable_why = ''
        self._l10c_clock_end = None
        self._final_clock = None
        from coretax_corporate_l10d import L10DHistory
        self._l10d_history = L10DHistory()
        self._counts = {'accepted': 0, 'pending': 0, 'excluded': 0, 'failed': 0}
        self._limits = {'responses': MAX_RESPONSES, 'body_bytes': MAX_BODY_BYTES,
                        'attempt_bytes': MAX_TOTAL_BYTES, 'drain_seconds': DRAIN_SECONDS}
    def _cancel(self, callback=None):
        if self.check_cancel:
            self.check_cancel()
        if callback is not None and callback is not self.check_cancel:
            callback()
    def _reason(self, reason):
        if reason not in self._reasons:
            self._reasons.append(reason)
    def _hold(self, path):
        expected = {parent: _ordinary_directory(parent) for parent in reversed([path, *path.parents])}
        self._guard.include(expected)
    def _sample_clock(self, page, check_cancel=None):
        """Optional browser environment evidence; driver failures reveal no text."""
        self._cancel(check_cancel)
        try:
            sample = page.evaluate(_BROWSER_CLOCK)
        except Exception:
            # Driver probes against test doubles or CDP may raise arbitrary errors.
            # The fallback is unavailable proof; no exception text is forwarded.
            sample = None
        self._cancel(check_cancel)
        if not isinstance(sample, dict) or set(sample) != {'epoch_ms', 'timezone'}:
            return None
        try:
            _capture_clock_interval({'attempt': self.attempt, 'start_ms': sample['epoch_ms'],
                                     'end_ms': sample['epoch_ms'], 'timezone': sample['timezone']}, self.attempt)
        except JsonSafetyError:
            return None
        return dict(sample)
    def __enter__(self):
        self._cancel()
        if self._active or self._listeners or self._result is not None:
            raise JsonSafetyError('Private capture attempt cannot be restarted')
        try:
            self._hold(self.folder)
            current = self.folder
            for name in self._relative.parts:
                self._cancel()
                current = current / name
                current.mkdir(exist_ok=name != self.attempt)
                self._hold(current)
            self._clock_start = self._sample_clock(self.page)
            self._active = True
            for event, callback in (('request', self._on_request), ('response', self._on_response),
                                    ('requestfinished', self._on_finished), ('requestfailed', self._on_failed)):
                self.context.on(event, callback)
                self._listeners.append((event, callback))
            return self
        except (OSError, ValueError):
            self.close()
            raise JsonSafetyError('Private capture folder cannot be safely acquired') from None
        except BaseException:
            self.close()
            raise
    def __exit__(self, exception_type, exception, traceback):
        try:
            self.close()
        except Exception:
            if exception_type is None:
                raise JsonSafetyError('Private capture cleanup failed') from None
        return False


JSON_OUTPUT_LAYOUT = 'tax-kind-v1'
_JSON_TAX_FOLDERS = {'PPh Badan': 'PPh Badan', 'PPh Pasal 21/26': 'SPT PPh 21',
                     'PPh Unifikasi': 'SPT PPh Unifikasi', 'PPN': 'PPN'}


def _json_output_layout(run):
    # None marks unpublished private custody (returns/ source paths).
    # Published boundaries require the stamped layout via
    # _require_json_output_layout; pre-stamp legacy ordinal layouts refuse there.
    if 'json_output_layout' not in run:
        return None
    layout = run['json_output_layout']
    if not isinstance(layout, str) or layout != JSON_OUTPUT_LAYOUT:
        raise JsonSafetyError('Unsupported JSON output layout')
    return layout


def _require_published_layout(published, layout):
    if published and layout != JSON_OUTPUT_LAYOUT:
        raise JsonSafetyError('Unsupported JSON output layout')


def _require_json_output_layout(run):
    if run.get('json_output_layout') != JSON_OUTPUT_LAYOUT:
        raise JsonSafetyError('Unsupported JSON output layout')
    return JSON_OUTPUT_LAYOUT


def _published_json_path(name, record, layout):
    if layout is None:
        return name.removeprefix('returns/')
    if not isinstance(layout, str) or layout != JSON_OUTPUT_LAYOUT:
        raise JsonSafetyError('Unsupported JSON output layout')
    # Directory names are fixed presentation labels, never source path fragments.
    tax = record.get('meta', {}).get('Jenis Pajak')
    label = _JSON_TAX_FOLDERS.get(tax, 'SPT Lainnya')
    return 'json/' + label + '/' + name.removeprefix('returns/json/')


def checkpoint_bodies(folder, capture, record, scope, *, published=False,
                      output_layout=None, check_cancel=None):
    """Reacquire original private bytes; reject lexical escapes before any read."""
    from pathlib import PurePosixPath
    if not isinstance(capture, dict):
        raise JsonSafetyError('Missing private capture checkpoint')
    reference = capture.get('manifest')
    if (not isinstance(reference, str) or '\\' in reference or ':' in reference
            or not re.fullmatch(r'returns/json/[0-9]{4,}/[a-f0-9]{32}/manifest\.json', reference)):
        raise JsonSafetyError('Unsafe private capture manifest reference')
    relative = PurePosixPath(reference)
    root = Path(folder).absolute()
    if '..' in root.parts:
        raise JsonSafetyError('Unsafe private capture folder')

    def hold(guard, directory):
        guard.include({parent: _ordinary_directory(parent)
                       for parent in reversed([directory, *directory.parents])})

    _require_published_layout(published, output_layout)

    def read(guard, name, maximum):
        if check_cancel:
            check_cancel()
        if published:
            name = _published_json_path(name, record, output_layout)
        hold(guard, (root / name).parent)
        with locked_file(root / name) as stream:
            raw = stream.read(maximum + 1)
        if len(raw) > maximum:
            raise JsonSafetyError('Private checkpoint exceeds its byte budget')
        if check_cancel:
            check_cancel()
        return raw

    try:
        with DirectoryGuard() as guard:
            raw = read(guard, reference, 8 * 1024 * 1024)
            if hashlib.sha256(raw).hexdigest() != capture.get('manifest_sha256'):
                raise JsonSafetyError('Private checkpoint manifest bytes changed')
            # Hash saja belum mengikat checkpoint ke SPT terpilih; manifest,
            # metadata, dan upaya capture harus cocok sebelum body dibuka.
            saved = _json(raw)
            if _has_secret(saved):
                raise JsonSafetyError('Private checkpoint metadata no longer meets privacy policy')
            expected = {**saved, 'manifest': reference, 'manifest_sha256': hashlib.sha256(raw).hexdigest()}
            if json.dumps(capture, sort_keys=True) != json.dumps(expected, sort_keys=True):
                raise JsonSafetyError('Private checkpoint manifest metadata changed')
            if (type(saved.get('version')) is not int or saved['version'] != 1
                    or saved.get('scope') != list(scope) or type(saved['scope'][1]) is not int
                    or saved.get('record_id') != record['record_id']
                    or saved.get('source_url') != record['list_url']
                    or saved.get('attempt') != relative.parent.name
                    or saved.get('detail_url') != record.get('detail_url')):
                raise JsonSafetyError('Private checkpoint identity or attempt changed')
            clock = (_capture_clock_interval(saved['clock_interval'], saved['attempt'])
                     if 'clock_interval' in saved else None)
            lifetime = (_capture_component_lifetime(saved['component_lifetime'], attempt=saved['attempt'],
                record_id=record['record_id'], source_url=record['list_url'], detail_url=record.get('detail_url'))
                if 'component_lifetime' in saved else None)
            providers = (_capture_corporate_reference_providers(saved['corporate_reference_providers'],
                attempt=saved['attempt'], record_id=record['record_id'],
                source_url=record['list_url'], detail_url=record.get('detail_url'))
                if 'corporate_reference_providers' in saved else None)
            if providers is not None and (lifetime is None or clock is None):
                raise JsonSafetyError('Private reference providers lack original lifetime or clock')
            l8_lifetime = (_capture_l8_lifetime(saved['corporate_l8_lifetime'], attempt=saved['attempt'],
                record_id=record['record_id'], source_url=record['list_url'], detail_url=record.get('detail_url'))
                if 'corporate_l8_lifetime' in saved else None)
            l7_lifetime = (_capture_l7_lifetime(saved['corporate_l7_lifetime'], attempt=saved['attempt'],
                record_id=record['record_id'], source_url=record['list_url'], detail_url=record.get('detail_url'))
                if 'corporate_l7_lifetime' in saved else None)
            l10b_lifetime = (_capture_l10b_lifetime(saved['corporate_l10b_lifetime'], attempt=saved['attempt'],
                record_id=record['record_id'], source_url=record['list_url'], detail_url=record.get('detail_url'))
                if 'corporate_l10b_lifetime' in saved else None)
            if l10b_lifetime is not None and lifetime is None:
                raise JsonSafetyError('Private L10-B history lacks its component lifetime')
            l10c_lifetime = (_capture_l10c_lifetime(saved['corporate_l10c_lifetime'], attempt=saved['attempt'],
                record_id=record['record_id'], source_url=record['list_url'], detail_url=record.get('detail_url'))
                if 'corporate_l10c_lifetime' in saved else None)
            if l7_lifetime is not None and lifetime is None:
                raise JsonSafetyError('Private L7 history lacks its component lifetime')
            if l10c_lifetime is not None and lifetime is None:
                raise JsonSafetyError('Private L10-C history lacks its component lifetime')
            if l8_lifetime is not None and lifetime is None:
                raise JsonSafetyError('Private L8 history lacks its component lifetime')
            descriptors = saved.get('responses')
            from coretax_corporate_l10d import validate_lifetime
            l10d_lifetime = (validate_lifetime(saved['corporate_l10d_lifetime'], lifetime)
                if 'corporate_l10d_lifetime' in saved else None)
            if not isinstance(descriptors, list) or len(descriptors) > MAX_RESPONSES:
                raise JsonSafetyError('Private checkpoint response budget changed')
            packets, total, seen = [], 0, set()
            for descriptor in descriptors:
                name = descriptor.get('relative_path')
                if (not isinstance(name, str) or '\\' in name or ':' in name
                        or PurePosixPath(name).parent != relative.parent
                        or not re.fullmatch(r'response-[0-9]{4,}\.json', PurePosixPath(name).name)
                        or name in seen or descriptor.get('attempt') != saved['attempt']
                        or 'clock_interval' in descriptor or 'component_lifetime' in descriptor
                        or 'corporate_l8_lifetime' in descriptor or 'corporate_l7_lifetime' in descriptor
                        or 'corporate_reference_providers' in descriptor or 'corporate_l10b_lifetime' in descriptor
                        or 'corporate_l10c_lifetime' in descriptor or 'corporate_l10d_lifetime' in descriptor
                        or descriptor.get('record_id') != record['record_id']
                        or descriptor.get('scope') != list(scope) or type(descriptor['scope'][1]) is not int
                        or type(descriptor.get('bytes')) is not int or descriptor['bytes'] < 0
                        or descriptor['bytes'] > MAX_BODY_BYTES):
                    raise JsonSafetyError('Unsafe private checkpoint response reference')
                seen.add(name)
                total += descriptor['bytes']
                if total > MAX_TOTAL_BYTES:
                    raise JsonSafetyError('Private checkpoint attempt budget changed')
                body = read(guard, name, MAX_BODY_BYTES)
                if len(body) != descriptor['bytes'] or hashlib.sha256(body).hexdigest() != descriptor.get('sha256'):
                    raise JsonSafetyError('Private checkpoint response bytes changed')
                payload = _json(body)
                if _has_secret(payload):
                    raise JsonSafetyError('Private checkpoint no longer meets privacy policy')
                context = _packet_context(
                    descriptor, clock=clock, lifetime=lifetime, providers=providers,
                    l8_lifetime=l8_lifetime, l7_lifetime=l7_lifetime, l10b_lifetime=l10b_lifetime,
                    l10c_lifetime=l10c_lifetime, l10d_lifetime=l10d_lifetime)
                packets.append({'body': body, 'payload': payload, 'context': context})
            receipt = (providers or {}).get('l10a_acquisition')
            if receipt:
                successful = {(item['context']['url'], item['context']['sequence']) for item in packets
                    if item['context'].get('url') in _L10A_CATALOG_EVIDENCE_URLS
                    and type(item['context'].get('sequence')) is int
                    and isinstance(item['payload'], dict) and item['payload'].get('IsSuccessful') is True}
                if not _valid_l10a_receipt(receipt, descriptors, successful, record.get('detail_url')):
                    raise JsonSafetyError('Corporate L10-A acquired response contradicts original custody')
            rate_receipt = (providers or {}).get('induk_rate_acquisition')
            if rate_receipt:
                successful = {(item['context']['url'], item['context']['sequence']) for item in packets
                    if isinstance(item['payload'], dict) and item['payload'].get('IsSuccessful') is True}
                if not _valid_induk_rate_receipt(rate_receipt, descriptors, successful, record.get('detail_url')):
                    raise JsonSafetyError('Corporate D11 acquired response contradicts original custody')
            return packets
    except (OSError, ValueError, TypeError, KeyError, IndexError):
        raise JsonSafetyError('Private checkpoint custody cannot be safely verified') from None


def _json_output_entries(run):
    """Derive a closed file set; never enumerate private job directories."""
    from pathlib import PurePosixPath
    layout = _json_output_layout(run)
    entries, seen, sources = [], set(), set()
    for record in run['records']:
        audit = record.get('detail_source')
        if audit is None:
            continue
        if not isinstance(audit, dict):
            raise JsonSafetyError('Invalid JSON evidence audit')
        capture = audit.get('capture')
        if capture is None and audit.get('used') != 'json':
            continue
        if not isinstance(capture, dict):
            raise JsonSafetyError('Missing JSON evidence capture')
        reference = capture.get('manifest')
        if (not isinstance(reference, str) or not re.fullmatch(
                r'returns/json/[0-9]{4,}/[a-f0-9]{32}/manifest\.json', reference)):
            raise JsonSafetyError('Unsafe JSON evidence manifest path')
        responses = capture.get('responses')
        if not isinstance(responses, list) or len(responses) > MAX_RESPONSES:
            raise JsonSafetyError('Invalid JSON evidence response set')
        items = [{'source_path': reference, 'sha256': capture.get('manifest_sha256'),
                  'maximum': 8 * 1024 * 1024}]
        for descriptor in responses:
            name = descriptor.get('relative_path') if isinstance(descriptor, dict) else None
            if (not isinstance(name, str) or '\\' in name or ':' in name
                    or PurePosixPath(name).parent != PurePosixPath(reference).parent
                    or not re.fullmatch(r'response-[0-9]{4,}\.json', PurePosixPath(name).name)):
                raise JsonSafetyError('Unsafe JSON evidence response path')
            items.append({'source_path': name, 'sha256': descriptor.get('sha256'),
                          'maximum': MAX_BODY_BYTES, 'bytes': descriptor.get('bytes')})
        for item in items:
            name = _published_json_path(item['source_path'], record, layout)
            digest = item['sha256']
            if (name.casefold() in seen or item['source_path'] in sources
                    or not isinstance(digest, str)
                    or not re.fullmatch(r'[0-9a-f]{64}', digest)):
                raise JsonSafetyError('Duplicate or invalid JSON evidence declaration')
            seen.add(name.casefold())
            sources.add(item['source_path'])
            item['relative_path'] = name
        entries.append((record, capture, items))
    return entries


def json_output_names(run):
    return [item['relative_path'] for _, _, items in _json_output_entries(run) for item in items]


def verified_json_names(run):
    # Deriving names rejects unknown explicit layouts even for empty runs.
    # Workbook-only exports may omit the stamp; published JSON may not.
    expected = json_output_names(run)
    if expected:
        _require_json_output_layout(run)
    if run.get('output_json', [] if not expected else None) != expected:
        raise JsonSafetyError('JSON output declaration differs from selected captures')
    return expected


def _verify_json_stream(stream, item, check_cancel=None):
    stream.seek(0)
    digest, total = hashlib.sha256(), 0
    for chunk in iter(lambda: stream.read(1048576), b''):
        if check_cancel:
            check_cancel()
        total += len(chunk)
        if total > item['maximum']:
            raise JsonSafetyError('JSON evidence exceeds its byte budget')
        digest.update(chunk)
    if (digest.hexdigest() != item['sha256']
            or 'bytes' in item and total != item['bytes']):
        raise JsonSafetyError('JSON evidence bytes changed')
    stream.seek(0)


@contextmanager
def json_custody(run, folder, *, published=True, target_layout=None, check_cancel=None):
    """Hold source-layout bytes; optionally relocate the same declared evidence."""
    if published:
        verified_json_names(run)
    entries = _json_output_entries(run)
    destinations = (_json_output_entries({**run, 'json_output_layout': target_layout})
                    if target_layout is not None else entries)
    target_items = {item['source_path']: item for _, _, items in destinations for item in items}
    if not entries:
        yield [], {}
        return
    root = Path(folder).absolute()
    if '..' in root.parts:
        raise JsonSafetyError('Unsafe JSON evidence folder')
    with DirectoryGuard() as guard, ExitStack() as readers:
        streams, items = {}, []
        for record, capture, record_items in entries:
            # Bind every byte to the unchanged manifest and literal selected scope.
            packets = checkpoint_bodies(root, capture, record,
                [run['npwp'], run['year'], run['year_basis']],
                published=published, output_layout=_json_output_layout(run), check_cancel=check_cancel)
            del packets
            for item in record_items:
                if check_cancel:
                    check_cancel()
                name = item['relative_path'] if published else item['source_path']
                parent = (root / name).parent
                guard.include({p: _ordinary_directory(p) for p in reversed([parent, *parent.parents])})
                stream = readers.enter_context(locked_file(root / name))
                _verify_json_stream(stream, item, check_cancel)
                destination = target_items[item['source_path']]
                streams[destination['relative_path']] = stream
                items.append(destination)
        yield items, streams
        for item in items:
            _verify_json_stream(streams[item['relative_path']], item, check_cancel)


def _selected_json_paths(entries):
    """Check both destinations without adding retired paths to the publish plan."""
    for _, _, items in entries:
        for item in items:
            yield item['relative_path'], item
            # A matching ordinal copy is a conflict check only, never an input.
            yield item['source_path'].removeprefix('returns/'), item


def verify_existing_json(run, folder):
    """Refuse changed selected destination evidence before CLI replacement.

    A destination can contain only some selected attempts. Missing new files
    are allowed; every existing selected file must match its declared bytes.
    """
    _json_output_layout(run)  # Refuse unknown explicit layouts before setting the destination.
    # Destination scan uses the current-layout view: a fresh private run has
    # no stamp yet, and its published destination is always tax-kind-v1.
    view = {**run, 'json_output_layout': JSON_OUTPUT_LAYOUT}
    entries = _json_output_entries(view)
    if not entries:
        return
    root = Path(folder).absolute()
    if '..' in root.parts:
        raise JsonSafetyError('Unsafe JSON evidence destination')
    with DirectoryGuard() as guard:
        guard.include({p: _ordinary_directory(p) for p in reversed([root, *root.parents])})
        for relative_path, item in _selected_json_paths(entries):
            parent = root
            parts = Path(relative_path).parts
            for index, component in enumerate(parts):
                if any(p.name.casefold() == component.casefold() and p.name != component
                       for p in parent.iterdir()):
                    raise JsonSafetyError('JSON evidence destination has a case alias')
                target = parent / component
                if not target.exists() and not target.is_symlink():
                    break
                if index == len(parts) - 1:
                    with locked_file(target) as stream:
                        _verify_json_stream(stream, item)
                else:
                    guard.include({target: _ordinary_directory(target)})
                    parent = target


def copy_held_json(items, streams, folder, check_cancel=None):
    """Copy declared evidence only; manifests retain their original references."""
    root = Path(folder).absolute()
    with DirectoryGuard() as guard:
        for item in items:
            if check_cancel:
                check_cancel()
            target = root / item['relative_path']
            for parent in reversed([target.parent, *target.parent.parents]):
                if parent == root or parent.is_relative_to(root):
                    parent.mkdir(exist_ok=True)
                    guard.include({p: _ordinary_directory(p) for p in reversed([parent, *parent.parents])})
            stream = streams[item['relative_path']]
            _verify_json_stream(stream, item, check_cancel)
            with target.open('xb') as destination:
                for chunk in iter(lambda: stream.read(1048576), b''):
                    if check_cancel:
                        check_cancel()
                    destination.write(chunk)
            with locked_file(target) as copied:
                _verify_json_stream(copied, item, check_cancel)
            stream.seek(0)
