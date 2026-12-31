"""Real Edge UI contracts, entirely synthetic and runner-only."""
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json

import pytest

from support_isolated_browser import browser as browser
from test_mpn import scope_run, payment_source, HEADER
from test_mpn_capture_protocol import snapshot

ORIGIN = 'https://coretax.intranet.pajak.go.id'


@contextmanager
def portal(browser, monkeypatch, *, rounded=False, empty=False, default_stuck=False, foreign=False,
           pending_catalog=False, delayed_mount=False, unrelated_sources=False,
           router_notification=False, grid_after_search=False, delayed_options=False,
           session_redirect=False, withheld_fresh_sources=False, request_language='en-US',
           delayed_page_size=False, page_size_label_delay=0, tooltip_action=False, delayed_dialog=False,
           body_dialog=False, existing_dialog=False, duplicate_parent=None, reference_type='Payment',
           parent_amounts=None, contradictory_parent=None, pending_child_navigation=None,
           dropdown_close_delay=0, catalog_response=None, parent_detail_codes=None,
           parent_detail_display=None, dialog_close_delay=0,
           period_clear_in_grid=False, ambiguous_period_clear=False,
           duplicate_period_widget=False, transaction_date_clear=None, reference_labels=False,
           direct_case=None, rounded_terminal=False, warm_search_first=None, warm_reset=None, size50=False,
           size100=False,
           blank_detail_classification=False, native_bootstrap=False):
    import coretax_mpn_ui as ui
    monkeypatch.setenv('SPT_MPN_DIRECT_PAGE_SIZE', '10')
    list_headers = ['Aksi', 'Tanggal Transaksi', 'Tanggal Posting', 'Jenis Pencatatan',
        'Detail Jenis Pencatatan', 'Mata Uang', 'Jenis Transaksi', 'Nilai Mata Uang',
        'Nilai Sisa dalam Mata Uang', 'Nilai Tukar', 'Jumlah', 'Nilai Sisa', 'Referensi',
        'KAP', 'Deskripsi KAP', 'KJS', 'Masa Pajak', 'Nomor Transaksi',
        'Tanggal Jatuh Tempo Pembayaran', 'Tanggal Utang Pajak Dapat Ditagih',
        'Tanggal Daluwarsa', 'Dibatalkan', 'NOP', 'Dapat Digunakan']
    detail_headers = ['Tanggal Transaksi', 'Tanggal Posting', 'Nomor Transaksi',
        'Jenis Pencatatan', 'Detail Jenis Pencatatan', 'Nilai Mata Uang',
        'Nilai Tukar Transaksi Induk', 'Jumlah', 'Referensi']
    header, detail = payment_source(amount='-1250.501')
    header.update(CurrencyCode='IDR', RevenueCode='411211', PaymentCode='100',
                  AccountingTypeCode='OtherTaxReturn', AccountingTypeDetailCode='DBP',
                  Reference='SYNTHETIC RAW REF', ReferenceNumber='SYNTHETIC REF', ReferenceType=reference_type,
                  TransactionNumber='SYNTHETIC-PARENT-0007')
    positive = deepcopy(detail)
    positive.update(RecordId='00000000-0000-4000-8000-000000000004')
    from coretax_mpn import MpnNumber
    positive['Amount'] = MpnNumber('40')
    if blank_detail_classification:
        detail.update(AccountingTypeCode=None, AccountingTypeDetailCode=None,
                      HeaderAccountingTypeCode=header['AccountingTypeCode'],
                      HeaderAccountingTypeDetailCode=header['AccountingTypeDetailCode'])
    if foreign:
        detail['HeaderRecordId'] = '00000000-0000-4000-8000-000000000099'
    parents = [header]
    if duplicate_parent:
        second = deepcopy(header)
        second['RecordId'] = '00000000-0000-4000-8000-000000000005'
        if duplicate_parent == 'distinct':
            second['AccountingTypeCode'] = 'SYNTHETIC-SECOND-TYPE'
        elif duplicate_parent == 'distinct-reference':
            second['ReferenceNumber'] = 'SYNTHETIC SECOND REF'
        parents.append(second)
        if contradictory_parent=='tin':
            second['TaxpayerTIN']='0000000000000999'
        elif contradictory_parent=='cancelled':
            second['IsCancelled']=True
    if parent_amounts is not None:
        assert len(parents)==len(parent_amounts)
        for parent, amount in zip(parents,parent_amounts):
            parent.update(CurrencyAmount=MpnNumber(amount), CurrencyAmountLeft=MpnNumber('0'),
                ExchangeRate=MpnNumber('1'), Amount=MpnNumber(amount), AmountLeft=MpnNumber('0'))
    if parent_detail_codes is not None:
        assert len(parent_detail_codes)==len(parents)
        for parent,code in zip(parents,parent_detail_codes):
            parent['AccountingTypeDetailCode']=code
    if direct_case or rounded_terminal:
        limit = {(True, False, False): 105, (False, True, False): 53,
                 (False, False, True): 13}.get((size100, size50, bool(rounded_terminal)), 11)
        qualifying = {(True, False): (50, 99), (False, True): (50,)}.get(
            (size100, size50), (10,))
        for ordinal in range(1, limit):
            parent = deepcopy(header)
            parent['RecordId'] = f'00000000-0000-4000-8000-{100 + ordinal:012d}'
            parent['PeriodCode'] = (header['PeriodCode'] if ordinal in qualifying
                                    and not rounded_terminal else '01012024')
            parent['TransactionNumber'] = f'SYNTHETIC-PARENT-{ordinal}'
            parents.append(parent)
    if direct_case == 'later_year_parent':
        header['PeriodCode'] = '01012024'
    if direct_case == 'credit_row':
        parents[10]['TransactionType'] = 'Credit'
    if direct_case == 'zero_row':
        parents[10]['Amount'] = 0
    list_raw = (snapshot(parents[:10], total=11)['raw'] if direct_case or rounded_terminal
                else snapshot([] if empty else parents)['raw'])
    if rounded_terminal:
        list_raw = list_raw.replace(b'"Payload":{', b'"Payload":{"Index":null,', 1)
    if direct_case == 'later_year_parent':
        # The first API-only detail needs an original caption for this range.
        detail['PeriodCode'] = '01032025'
    detail_raw = snapshot([positive, detail], kind='detail', parent=HEADER)['raw']
    main = r'''
    let searches=0;
    const head=(table,labels)=>{let tr=document.createElement('tr');for(let label of labels){let th=document.createElement('th');th.textContent=label;tr.append(th);}table.tHead.append(tr);};
    function dropdown(id){const parent=document.getElementById(id);const panel=document.createElement('div');panel.className='p-dropdown-panel';for(const text of id==='IsDebitIsCredit'?['Debit','Credit']:['Yes','No']){let o=document.createElement('div');o.setAttribute('role','option');o.textContent=text;o.onclick=()=>{parent.querySelector('.p-dropdown-label').textContent=text;panel.remove();};panel.append(o);}document.body.append(panel);}
    const number=n=>Number(n).toLocaleString('id-ID',{minimumFractionDigits:2,maximumFractionDigits:ROUNDED?2:3});
    const cells=(tr,values)=>{for(const value of values){let td=document.createElement('td');td.textContent=value;tr.append(td);}};
    const payload=(kind,id,filters)=>({[kind==='list'?'TaxpayerAggregateIdentifier':'RecordId']:id,First:0,Rows:10,SortField:kind==='list'?'PostingDate':'TransactionDate',SortOrder:-1,LanguageId:LANGUAGE,Filters:filters});
    async function loadList(){searches++;const filters=[{PropertyName:'IsCancelled',Value:'0',MatchMode:'equals',CaseSensitive:true,AsString:false}];if(document.querySelector('#ShowZeroValue .p-dropdown-label').textContent==='No')filters.push({PropertyName:'Amount',Value:0,MatchMode:'notEquals'});const type=document.querySelector('#IsDebitIsCredit .p-dropdown-label').textContent;if(type==='Debit'||type==='Credit')filters.push({PropertyName:'TransactionType',Value:type,MatchMode:'equals'});if(searches<=2||STUCK)filters.push({PropertyName:'TransactionDate',Value:['2026/09/01','2026/10/26'],MatchMode:'between'});const response=await fetch('/accounting/api/taxpayeraccounting/list',{method:'POST',body:JSON.stringify(payload('list',TAXPAYER,filters))});const body=await response.json();const table=document.querySelector('acc-balance-sheet-light-grid table');table.tBodies[0].replaceChildren();for(const row of body.Payload.Data){const tr=document.createElement('tr');const td=document.createElement('td');const button=document.createElement('button');button.title='Detail Transaksi';button.innerHTML='<span class="pi pi-list"></span>';button.onclick=()=>detail(row.RecordId);td.append(button);tr.append(td);cells(tr,['01-02-2026','01-02-2026','OtherTaxReturn','DBP',row.CurrencyCode,row.TransactionType,'0','0','1','1','0','SYNTHETIC REF',row.RevenueCode,'SYNTHETIC KAP',row.PaymentCode,row.PeriodCode,row.TransactionNumber,'','','','','','']);table.tBodies[0].append(tr);}}
    async function detail(id){const host=document.getElementById('isShowDetail');host.style.display='block';const response=await fetch('/accounting/api/taxpayeraccounting/listdetail',{method:'POST',body:JSON.stringify(payload('detail',id,[]))});const body=await response.json();const table=host.querySelector('table');table.tBodies[0].replaceChildren();for(const row of body.Payload.Data){let tr=document.createElement('tr');cells(tr,['01-02-2026','01-02-2026',row.TransactionNumber,row.AccountingTypeCode,row.AccountingTypeDetailCode,number(row.CurrencyAmount),number(row.HeaderExchangeRate),number(row.Amount),row.ReferenceNumber]);table.tBodies[0].append(tr);}}
    document.addEventListener('DOMContentLoaded',()=>{head(document.querySelector('acc-balance-sheet-light-grid table'),LISTHEAD);head(document.querySelector('#isShowDetail table'),DETAILHEAD);document.querySelector('form').onsubmit=e=>{e.preventDefault();loadList();};for(const id of ['ShowZeroValue','ShowCancelledTransaction','IsDebitIsCredit'])document.querySelector('#'+id+' .p-dropdown-trigger').onclick=()=>dropdown(id);document.querySelector('.p-dialog-header-close').onclick=()=>document.getElementById('isShowDetail').style.display='none';loadList();if(PENDING_REFERENCE)fetch(PENDING_REFERENCE);});
    '''
    if native_bootstrap:
        main = main.replace('loadList();if(PENDING_REFERENCE)fetch(PENDING_REFERENCE);',
                            'if(PENDING_REFERENCE)fetch(PENDING_REFERENCE);', 1)
    if warm_reset is not None:
        assert warm_search_first is not None
        main = 'let retainedOffset='+str(warm_search_first)+';window.syntheticResetClicks=0;' + main
        main = main.replace("JSON.stringify(payload('list',TAXPAYER,filters))",
                            "JSON.stringify({...payload('list',TAXPAYER,filters),First:searches>1?retainedOffset:0,"
                            "Rows:"+("selectedSize" if delayed_page_size else str(25 if warm_search_first==25 else 10))+"})")
        main += '''
        document.addEventListener('DOMContentLoaded',()=>{
            for(const button of document.querySelectorAll('[data-synthetic-first]')){
                button.onclick=()=>{window.syntheticResetClicks++;RESET;loadList();};
            }
        });
        '''.replace('RESET', 'retainedOffset=0' if warm_reset != 'ineffective' else 'void 0')
    elif warm_search_first is not None:
        main = main.replace("JSON.stringify(payload('list',TAXPAYER,filters))",
                            "JSON.stringify({...payload('list',TAXPAYER,filters),"
                            "First:searches>1?"+str(warm_search_first)+":0})")
    if rounded_terminal:
        main = main.replace('async function loadList(){', 'async function loadList(first=0){')
        main = main.replace("JSON.stringify(payload('list',TAXPAYER,filters))",
                            "JSON.stringify({...payload('list',TAXPAYER,filters),First:first})")
    if rounded_terminal or direct_case and direct_case != 'no_session':
        main += """
        sessionStorage.setItem('cats-angular-clientuser:synthetic',
            JSON.stringify({token_type:'Bearer',access_token:'SYNTHETIC_MPN_TOKEN'}));
        """
    if dialog_close_delay:
        main = main.replace("document.querySelector('.p-dialog-header-close').onclick=()=>document.getElementById('isShowDetail').style.display='none';",
            "document.querySelector('.p-dialog-header-close').onclick=()=>{window.syntheticCloseClicks=(window.syntheticCloseClicks||0)+1;"
            "setTimeout(()=>document.getElementById('isShowDetail').style.display='none',"+str(dialog_close_delay)+");};")
    if period_clear_in_grid:
        # Same inspected ui-grid; control is a sibling of p-table, not
        # contained in p-table. It resets the synthetic default date filter.
        main = 'let syntheticPeriodCleared=false;' + main
        main = main.replace('searches<=2||STUCK',
                            '!syntheticPeriodCleared&&(searches<=2||STUCK)')
        main = main.replace('loadList();if(PENDING_REFERENCE)fetch(PENDING_REFERENCE);',
                            "document.querySelector('#filterPeriodCode .p-dropdown-clear-icon').onclick=()=>{syntheticPeriodCleared=true;};"
                            'loadList();if(PENDING_REFERENCE)fetch(PENDING_REFERENCE);')
    if dropdown_close_delay != 0:
        removal = ("panel.classList.add('synthetic-closing');" if dropdown_close_delay is None else
                   "panel.classList.add('synthetic-closing');setTimeout(()=>panel.remove()," + str(dropdown_close_delay) + ");")
        main = main.replace("textContent=text;panel.remove();", "textContent=text;" + removal)
    main = "window.syntheticDropdownClicks=0;" + main.replace(
        "o.onclick=()=>{parent.querySelector", "o.onclick=()=>{window.syntheticDropdownClicks++;parent.querySelector").replace(
        "onclick=()=>dropdown(id);", "onclick=()=>{window.syntheticDropdownClicks++;dropdown(id);};")
    if parent_amounts is not None:
        main = main.replace("row.TransactionType,'0','0','1','1','0',",
            "row.TransactionType,number(row.CurrencyAmount),number(row.CurrencyAmountLeft),"
            "number(row.ExchangeRate),number(row.Amount),number(row.AmountLeft),")
    if tooltip_action:
        main = main.replace("button.title='Detail Transaksi';", "button.type='button';button.id='ViewButton';")
    main = main.replace("'OtherTaxReturn','DBP',row.CurrencyCode", "row.AccountingTypeCode,row.AccountingTypeDetailCode,row.CurrencyCode")
    if parent_detail_display is not None:
        main=main.replace('row.AccountingTypeCode,row.AccountingTypeDetailCode,row.CurrencyCode',
            'row.AccountingTypeCode,'+json.dumps(parent_detail_display)+',row.CurrencyCode')
    main = main.replace("'SYNTHETIC REF',row.RevenueCode", "row.ReferenceType==='ICT_RCIT'?'Tax Return Reference':row.ReferenceNumber,row.RevenueCode")
    if body_dialog:
        main = main.replace("const host=document.getElementById('isShowDetail');host.style.display='block';",
            "const component=document.getElementById('isShowDetail');"
            "const host=component.querySelector('[role=dialog]');const mask=document.createElement('div');"
            "mask.className='p-dialog-mask p-component-overlay';host.classList.add('p-dialog','p-component');"
            "host.setAttribute('aria-labelledby','synthetic-detail-title');host.querySelector('.p-dialog-title').id='synthetic-detail-title';"
            "mask.append(host);document.body.append(mask);host.style.display='block';")
        main = main.replace("document.getElementById('isShowDetail').style.display='none'",
            "document.querySelector('body>.p-dialog-mask').remove()")
    if delayed_dialog:
        main = main.replace("host.style.display='block';", "setTimeout(()=>host.style.display='block',250);")
    if delayed_page_size:
        main = 'let selectedSize='+str(25 if warm_search_first==25 else 10)+';' + main.replace(
            'Rows:10,SortField:', "Rows:(kind==='list'?selectedSize:10),SortField:")
        main = main.replace('async function loadList(){searches++;',
            "async function loadList(){searches++;const trigger=document.querySelector('.p-paginator .p-dropdown-trigger');"
            "trigger.disabled=true;setTimeout(()=>trigger.disabled=false,1200);")
        main = main.replace("document.addEventListener('DOMContentLoaded',()=>{",
            "document.addEventListener('DOMContentLoaded',()=>{"
            "document.querySelector('.p-paginator .p-dropdown-trigger').onclick=()=>{"
            "const panel=document.createElement('div');panel.className='p-dropdown-panel';"
            "for(const size of [10,25,50,100]){const option=document.createElement('div');"
            "option.setAttribute('role','option');option.textContent=String(size);"
            "option.onclick=()=>{selectedSize=size;document.querySelector('.p-paginator .p-dropdown-label').textContent=String(size);panel.remove();loadList();};"
            "panel.append(option);}setTimeout(()=>document.body.append(panel),250);};")
        if page_size_label_delay:
            main = main.replace(
                "document.querySelector('.p-paginator .p-dropdown-label').textContent=String(size);",
                "setTimeout(()=>document.querySelector('.p-paginator .p-dropdown-label').textContent=String(size),"
                + str(page_size_label_delay) + ");")
    if grid_after_search:
        main = main.replace('async function loadList(){searches++;',
            "async function loadList(){if(!document.querySelector('acc-balance-sheet-light-grid')){"
            "await new Promise(resolve=>setTimeout(resolve,250));document.querySelector('form').after(savedGrid);}searches++;")
        main = 'let savedGrid;' + main.replace(
            'loadList();if(PENDING_REFERENCE)fetch(PENDING_REFERENCE);',
            "savedGrid=document.querySelector('acc-balance-sheet-light-grid');savedGrid.remove();if(PENDING_REFERENCE)fetch(PENDING_REFERENCE);")
        # The real grid is first created by Cari, so only that search gets the default date filter.
        main = main.replace('searches<=2||STUCK', 'searches<=1||STUCK')
    if delayed_options:
        main = main.replace('document.body.append(panel);', 'setTimeout(()=>document.body.append(panel),250);')
    if router_notification:
        main = main.replace("document.addEventListener('DOMContentLoaded',()=>{",
            "document.addEventListener('DOMContentLoaded',()=>{history.replaceState(null,'',location.href);")
    if delayed_mount:
        main = main.replace("document.addEventListener('DOMContentLoaded',()=>{",
                            'const initialize=()=>{').replace(
            'loadList();if(PENDING_REFERENCE)fetch(PENDING_REFERENCE);});',
            "loadList();if(PENDING_REFERENCE)fetch(PENDING_REFERENCE);};"
            "document.addEventListener('DOMContentLoaded',()=>setTimeout(()=>{"
            "document.body.append(document.getElementById('late-owner').content.cloneNode(true));"
            "initialize();},250));")
    if pending_child_navigation is not None:
        main += '''
        document.addEventListener('click',event=>{
          const button=event.target.closest('button');
          if(!button)return;
          const selected=CHILD_ACTION==='open' ?
            button.closest('acc-balance-sheet-light-grid')&&button.querySelector('.pi-list') :
            button.classList.contains('p-dialog-header-close');
          if(selected){window.syntheticActionClicks=(window.syntheticActionClicks||0)+1;
            document.getElementById('synthetic-child').src='/synthetic-pending-child';}
        },true);
        '''.replace('CHILD_ACTION',json.dumps(pending_child_navigation))
    reference_path = ('/referencedata/api/currentreferencedata/id-ID/'
        'ACCOUNTING_TYPE,ACCOUNTING_TYPE_DETAIL,REVENUE_CHART_OF_ACCOUNTS_6_DIGITS_SEGMENT,PERIOD')
    if unrelated_sources:
        main = main.replace('loadList();if(PENDING_REFERENCE)fetch(PENDING_REFERENCE);',
            "loadList();fetch('/accounting/id-ID/main.synthetic.js');fetch("
            + json.dumps(reference_path) + ",{method:'POST'});if(PENDING_REFERENCE)fetch(PENDING_REFERENCE);")
    if transaction_date_clear is not None:
        # The real date clear can emit one stale grid query before the next
        # Search reconciles the form. Only that actual date action removes it.
        main = 'let syntheticDateCleared=false;window.syntheticDateClicks=0;window.syntheticSearchClicks=0;' + main
        main = main.replace('searches<=2||STUCK', '!syntheticDateCleared&&(searches<=2||STUCK)')
        if transaction_date_clear == 'extra_filter':
            main = main.replace("const response=await fetch('/accounting/api/taxpayeraccounting/list'",
                "filters.push({PropertyName:'SyntheticUnreviewed',Value:'SYNTHETIC',MatchMode:'equals'});"
                "const response=await fetch('/accounting/api/taxpayeraccounting/list'")
        if transaction_date_clear == 'different_date_mode':
            main = main.replace("MatchMode:'between'", "MatchMode:'equals'")
        if transaction_date_clear == 'modified_cancelled':
            main = main.replace("PropertyName:'IsCancelled',Value:'0'", "PropertyName:'IsCancelled',Value:'1'")
        main = main.replace('e.preventDefault();loadList();',
                            'e.preventDefault();window.syntheticSearchClicks++;loadList();')
        main = main.replace('loadList();if(PENDING_REFERENCE)fetch(PENDING_REFERENCE);',
            "for(const button of document.querySelectorAll('[data-synthetic-date-clear]')){"
            "button.onclick=()=>{window.syntheticDateClicks++;loadList();"
            + ('' if transaction_date_clear == 'ineffective' else 'syntheticDateCleared=true;') + '};}'
            'loadList();if(PENDING_REFERENCE)fetch(PENDING_REFERENCE);')
        if transaction_date_clear != 'foreign':
            target = ('acc-balance-sheet-light-grid ui-grid' if transaction_date_clear == 'sibling_table'
                      else 'acc-balance-sheet-light-grid thead')
            opening, closing = ('<table><thead><tr><th>', '</th></tr></thead></table>') if transaction_date_clear == 'sibling_table' else ('<tr><th>', '</th></tr>')
            main = main.replace('head(document.querySelector(\'acc-balance-sheet-light-grid table\'),LISTHEAD);',
                "head(document.querySelector('acc-balance-sheet-light-grid table'),LISTHEAD);"
                "const dateTemplate=document.getElementById('synthetic-date-template');"
                'document.querySelector(' + json.dumps(target) + ").insertAdjacentHTML('beforeend',"
                + json.dumps(opening) + '+dateTemplate.innerHTML+' + json.dumps(closing) + ');dateTemplate.remove();')
    if reference_labels:
        main = main.replace('row.AccountingTypeCode,row.AccountingTypeDetailCode,',
                            "'Synthetic accounting label','Synthetic detail label',")
        main = main.replace('row.PaymentCode,row.PeriodCode,row.TransactionNumber',
                            "row.PaymentCode,'Synthetic period label',row.TransactionNumber")
    main = ('const LANGUAGE=' + json.dumps(request_language) + ';const PENDING_REFERENCE=' + json.dumps(reference_path if pending_catalog or catalog_response is not None else '') + ';'
            + 'const TAXPAYER=' + json.dumps(scope_run()['sources'][0]['url'].rsplit('/', 1)[-1]) + ';'
            + 'const LISTHEAD=' + json.dumps(list_headers) + ';const DETAILHEAD=' + json.dumps(detail_headers) + ';'
            + 'const ROUNDED=' + json.dumps(rounded) + ';const STUCK=' + json.dumps(default_stuck) + ';' + main).encode()
    vendor = b'/* Synthetic vendor only; no portal source or taxpayer data. */'
    pins = {'/accounting/id-ID/main.synthetic.js': hashlib.sha256(main).hexdigest(),
            '/accounting/id-ID/vendor.synthetic.js': hashlib.sha256(vendor).hexdigest()}
    if direct_case in ('success', 'later_year_parent', 'mixed_providers'):
        if direct_case == 'mixed_providers':
            paths = list(pins)
            monkeypatch.setattr(ui, 'SOURCE_PINS', {paths[0]: pins[paths[0]], 'synthetic-old-vendor': 'a' * 64})
            monkeypatch.setattr(ui, 'CURRENT_SOURCE_PINS',
                                {'synthetic-new-main': 'b' * 64, paths[1]: pins[paths[1]]})
        else:
            monkeypatch.setattr(ui, 'CURRENT_SOURCE_PINS', pins)
            if direct_case == 'later_year_parent' or native_bootstrap:
                monkeypatch.setattr('coretax_mpn.CURRENT_SOURCE_PINS', pins)
    else:
        monkeypatch.setattr(ui, 'SOURCE_PINS', pins)
    html = '''<!doctype html><html lang="id-ID"><head>
      <script defer src="/accounting/id-ID/main.synthetic.js"></script>
      <script defer src="/accounting/id-ID/vendor.synthetic.js"></script></head><body>
      <acc-balance-sheet-light><form>
      <ui-dropdown id="ShowZeroValue"><span class="p-dropdown-label">No</span><button type="button" class="p-dropdown-trigger">Open</button></ui-dropdown>
      <ui-dropdown id="ShowCancelledTransaction"><span class="p-dropdown-label">No</span><button type="button" class="p-dropdown-trigger">Open</button></ui-dropdown>
      <label for="IsDebitIsCredit">Menampilkan Debit/Kredit</label>
      <ui-dropdown id="IsDebitIsCredit"><span class="p-dropdown-label">Please select</span><button type="button" class="p-dropdown-trigger">Open</button></ui-dropdown>
      <button id="submit" type="submit">Cari</button></form>
      <acc-balance-sheet-light-grid><ui-grid><p-table><table><thead></thead><tbody></tbody></table></p-table></ui-grid></acc-balance-sheet-light-grid>
      <p-dialog id="isShowDetail" style="display:none"><div role="dialog"><span class="p-dialog-title">Detail Transaksi</span><button class="p-dialog-header-close">Close</button><ui-grid><p-table><table><thead></thead><tbody></tbody></table></p-table></ui-grid></div></p-dialog>
      </acc-balance-sheet-light></body></html>'''
    if period_clear_in_grid or ambiguous_period_clear:
        owner = '<acc-balance-sheet-light-grid><ui-grid><p-table>'
        extra = ('<div id="filterPeriodCode"><button type="button" '
                 'class="p-dropdown-clear-icon" aria-label="Clear period">X</button></div>')
        if ambiguous_period_clear:
            extra += ('<div id="filterPeriodCode"><button type="button" '
                      'class="p-dropdown-clear-icon">X</button></div>')
        assert html.count(owner) == 1
        html = html.replace(owner, '<acc-balance-sheet-light-grid><ui-grid>'
                            + extra + '<p-table>', 1)
    if duplicate_period_widget:
        if not period_clear_in_grid or ambiguous_period_clear:
            raise ValueError('Synthetic duplicate owner requires one reviewed clear icon')
        # A duplicate control ID without another clear icon must not authorize
        # clicking the first visible icon based on its uniqueness alone.
        html = html.replace('<div id="filterPeriodCode"><button',
                            '<div id="filterPeriodCode"></div><div id="filterPeriodCode"><button', 1)
    if transaction_date_clear is not None:
        calendar = ('<ui-input-date><div class="input-date-container p-inputgroup">'
            '<p-calendar id="filterTransactionDate"><input id="TransactionDate" readonly></p-calendar>'
            '<button type="button" class="p-button-secondary" aria-label="Clear date" data-synthetic-date-clear>'
            '<span class="p-button-icon pi pi-times"></span></button></div></ui-input-date>')
        if transaction_date_clear == 'duplicate_calendar':
            calendar = calendar.replace('<p-calendar ', '<p-calendar id="filterTransactionDate"></p-calendar><p-calendar ', 1)
        if transaction_date_clear == 'duplicate_button':
            calendar = calendar.replace('</div>', '<button type="button" class="p-button-secondary" aria-label="Clear date" data-synthetic-date-clear><span class="pi pi-times"></span></button></div>', 1)
        if transaction_date_clear == 'wrong_input':
            calendar = calendar.replace('id="TransactionDate"', 'id="PostingDate"')
        if transaction_date_clear == 'wrong_icon':
            calendar = calendar.replace('pi pi-times', 'pi pi-calendar')
        if transaction_date_clear == 'missing_parent':
            calendar = calendar.replace('<div class="input-date-container p-inputgroup">',
                                        '<span class="input-date-container p-inputgroup">').replace('</div>', '</span>')
        if transaction_date_clear == 'disabled':
            calendar = calendar.replace('data-synthetic-date-clear>', 'data-synthetic-date-clear disabled>')
        if transaction_date_clear == 'hidden':
            calendar = calendar.replace('data-synthetic-date-clear>', 'data-synthetic-date-clear style="display:none">')
        if transaction_date_clear == 'foreign':
            html = html.replace('</body>', calendar + '</body>')
        else:
            html = html.replace('</body>', '<template id="synthetic-date-template">' + calendar + '</template></body>')
    if warm_reset is not None and warm_reset != 'missing':
        button = ('<button type="button" data-synthetic-first class="p-paginator-first">First</button>'
                  if warm_reset != 'numbered' else
                  '<button type="button" data-synthetic-first class="p-paginator-page">1</button>')
        if warm_reset == 'ambiguous':
            button += button
        if warm_reset == 'disabled':
            button = button.replace('type="button"', 'type="button" disabled')
        html = html.replace('</p-table>', '<div class="p-paginator">'+button+'</div></p-table>',1)
    if rounded_terminal:
        html = html.replace('</table></p-table>', '</table><button type="button" '
            'class="p-paginator-next" onclick="this.disabled=true;loadList(10)">Next</button></p-table>', 1)
    elif direct_case:
        html = html.replace('</table></p-table>', '</table><button type="button" '
            'class="p-paginator-next" onclick="window.syntheticNext=true">Next</button></p-table>', 1)
    if delayed_page_size:
        picker = ('<span class="p-dropdown-label">'+str(25 if warm_search_first==25 else 10)
                  +'</span><button type="button" class="p-dropdown-trigger">Size</button>')
        if warm_reset is not None and warm_reset != 'missing':
            html = html.replace('<div class="p-paginator">','<div class="p-paginator">'+picker,1)
        else:
            html = html.replace('</p-table>','<div class="p-paginator">'+picker+'</div></p-table>',1)
    if body_dialog:
        html = html.replace('<p-dialog id="isShowDetail"', '<p-dialog header="Detail Transaksi" id="isShowDetail"')
    if existing_dialog:
        html = html.replace('</body>', '<div class="p-dialog-mask p-component-overlay"><div role="dialog" class="p-dialog p-component">SYNTHETIC OLD DIALOG</div></div></body>')
    if pending_child_navigation is not None:
        html = html.replace('</body>', '<iframe id="synthetic-child"></iframe></body>')
    if delayed_mount:
        html = html.replace('<body>', '<body><template id="late-owner">').replace(
            '</body>', '</template></body>')
    metrics = {'list': [], 'detail': [], 'unknown': 0, 'references': [], 'unrelated': [], 'documents': 0, 'initiations': 0,
               'pending_children': []}
    context = browser.new_context(service_workers='block', locale='id-ID', timezone_id='Asia/Jakarta',
                                   viewport={'width': 1600, 'height': 1000})
    context._spt_financial_route_policy = 'service_workers_blocked'
    def unexpected_adapter_get(*args, **kwargs):
        raise AssertionError('Synthetic browser fixture refuses unexpected adapter HTTP')
    monkeypatch.setattr(context.request, 'get', unexpected_adapter_get)
    page = context.new_page()
    original_goto = page.goto
    def goto(*args, **kwargs):
        metrics['initiations'] += 1
        return original_goto(*args, **kwargs)
    monkeypatch.setattr(page, 'goto', goto)
    def route(request_route):
        request = request_route.request
        path = request.url.removeprefix(ORIGIN)
        if path == '/accounting/id-ID/balancesheet/' + scope_run()['sources'][0]['url'].rsplit('/', 1)[-1]:
            metrics['documents'] += 1
            if session_redirect and (metrics['documents'] == 1 or session_redirect == 'recurs' and metrics['documents'] == 3):
                request_route.fulfill(body="<script>location.replace('/accounting/id-ID/')</script>", content_type='text/html')
            else:
                request_route.fulfill(body=html, content_type='text/html')
        elif session_redirect and path == '/accounting/id-ID/':
            request_route.fulfill(body="<script>location.replace('/accounting/id-ID/auth-callback?code=SYNTHETIC')</script>", content_type='text/html')
        elif session_redirect and path == '/accounting/id-ID/auth-callback?code=SYNTHETIC':
            target = '/accounting/id-ID/balancesheet/' + scope_run()['sources'][0]['url'].rsplit('/', 1)[-1]
            request_route.fulfill(body="<script>history.replaceState({},'','/');location.replace(" + json.dumps(target) + ")</script>", content_type='text/html')
        elif path in pins:
            if withheld_fresh_sources and metrics['documents'] > 1:
                request_route.fulfill(status=404, body='Synthetic absent provider', content_type='text/plain')
                return
            if request.resource_type != 'script':
                metrics['unrelated'].append(request.resource_type)
            request_route.fulfill(body=main if 'main.' in path else vendor, content_type='application/javascript')
        elif path == '/accounting/api/taxpayeraccounting/list':
            metrics['list'].append(request.post_data_json)
            raw = list_raw
            requested_size = {(True, False): 100, (False, True): 50}.get((size100, size50))
            if requested_size is not None and request.post_data_json['Rows'] == requested_size:
                first = request.post_data_json['First']
                if (first, native_bootstrap) != (0, False):
                    assert request.all_headers().get('authorization') == 'Bearer SYNTHETIC_MPN_TOKEN'
                assert first in (0, requested_size, 2 * requested_size)
                total = requested_size + 1 if first == 0 else first + requested_size
                raw = snapshot(parents[first:first+requested_size], total=total)['raw'].replace(
                    b'"Payload":{', b'"Payload":{"Index":null,', 1)
            elif rounded_terminal and request.post_data_json['First'] in (10, 20):
                first = request.post_data_json['First']
                if first == 20:
                    assert request.all_headers().get('authorization') == 'Bearer SYNTHETIC_MPN_TOKEN'
                selected = parents[10:] if first == 10 else parents[:1] if rounded_terminal == 'nonempty' else []
                raw = snapshot(selected, total=20)['raw'].replace(
                    b'"Payload":{', b'"Payload":{"Index":null,', 1)
            elif direct_case and request.post_data_json['First'] == 10:
                assert request.all_headers().get('authorization') == 'Bearer SYNTHETIC_MPN_TOKEN'
                assert request.post_data_json['Rows'] == 10
                assert [(item['PropertyName'], item['Value']) for item in request.post_data_json['Filters']] == [
                    ('IsCancelled', '0'), ('Amount', 0), ('TransactionType', 'Debit')]
                assert type(request.post_data_json['Filters'][1]['Value']) is int
                raw = snapshot([] if direct_case == 'short_page' else parents[10:], total=11)['raw']
            request_route.fulfill(body=raw, content_type='application/json')
        elif path == '/accounting/api/taxpayeraccounting/listdetail':
            metrics['detail'].append(request.post_data_json)
            raw = detail_raw
            if direct_case and request.post_data_json['RecordId'] != HEADER:
                assert request.all_headers().get('authorization') == 'Bearer SYNTHETIC_MPN_TOKEN'
                parent_id = request.post_data_json['RecordId']
                qualifying = {(True, False): [50, 99], (False, True): [50]}.get(
                    (size100, size50), [10])
                assert parent_id in {parents[index]['RecordId'] for index in qualifying}
                if direct_case != 'wrong_parent':
                    raw = raw.replace(HEADER.encode(), parent_id.encode())
                detail_base = 0x900000000000 + int(parent_id[-12:], 16)
                detail_ids = (
                    f'00000000-0000-4000-8000-{detail_base + 1:012x}'.encode(),
                    f'00000000-0000-4000-8000-{detail_base + 2:012x}'.encode(),
                )
                raw = raw.replace(
                    b'00000000-0000-4000-8000-000000000003', detail_ids[0],
                ).replace(
                    b'00000000-0000-4000-8000-000000000004', detail_ids[1],
                )
            if duplicate_parent and request.post_data_json['RecordId'] != HEADER:
                raw = raw.replace(HEADER.encode(),request.post_data_json['RecordId'].encode()).replace(
                    b'00000000-0000-4000-8000-000000000003',b'00000000-0000-4000-8000-000000000008').replace(
                    b'00000000-0000-4000-8000-000000000004',b'00000000-0000-4000-8000-000000000009')
            request_route.fulfill(body=raw, content_type='application/json')
        elif path == '/synthetic-pending-child' and pending_child_navigation is not None:
            metrics['pending_children'].append(request_route)
        elif path == reference_path and catalog_response is not None:
            request_route.fulfill(body=json.dumps(catalog_response),content_type='application/json')
        elif path == reference_path and pending_catalog:
            metrics['references'].append(request_route)  # Intentionally unresolved dependency.
        elif path == reference_path and unrelated_sources and request.method == 'POST':
            metrics['unrelated'].append('POST')
            request_route.fulfill(body=b'{}', content_type='application/json')
        else:
            metrics['unknown'] += 1
            request_route.abort()
    page.route('**/*', route)
    try:
        yield page, metrics
    finally:
        context.close()


@pytest.mark.parametrize('rounded,expected', [(False, 'dom'), (True, 'json')])
def test_real_ui_uses_full_dom_or_whole_detail_json_without_losing_source_precision(browser, tmp_path, monkeypatch, rounded, expected):
    from coretax_mpn_browser import collect_mpn
    with portal(browser, monkeypatch, rounded=rounded) as (page, metrics):
        run = scope_run()
        collect_mpn(page, run, tmp_path)
        assert run['complete'] and run['mpn']['status'] == 'COMPLETE'
        assert run['mpn']['rows'][0]['source'] == expected
        assert run['mpn']['rows'][0]['amount'] == '-1250.501'
        assert len(metrics['detail']) == 1
        assert len(metrics['list']) == 4 and metrics['unknown'] == 0
        assert [f['PropertyName'] for f in metrics['list'][-1]['Filters']] == ['IsCancelled', 'Amount', 'TransactionType']



@pytest.mark.parametrize(('case', 'detail_source'), [
    ('success', 'dom'), ('success', 'json-first'), ('short_page', 'dom'), ('wrong_parent', 'dom'),
    ('no_session', 'dom'), ('mixed_providers', 'dom'), ('credit_row', 'dom'), ('zero_row', 'dom'),
])
def test_direct_api_uses_owned_search_and_view_to_read_later_pages(browser, tmp_path, monkeypatch, case, detail_source):
    from coretax_mpn import MpnSafetyError, mpn_custody
    from coretax_mpn_browser import collect_mpn

    with portal(browser, monkeypatch, direct_case=case) as (page, metrics):
        run = scope_run()
        if case in ('wrong_parent', 'credit_row', 'zero_row'):
            with pytest.raises(MpnSafetyError):
                collect_mpn(page, run, tmp_path, direct_api=True, detail_source=detail_source)
        else:
            collect_mpn(page, run, tmp_path, direct_api=True, detail_source=detail_source)

        assert not page.evaluate('Boolean(window.syntheticNext)')
        assert metrics['unknown'] == 0
        assert len(metrics['detail']) == {
            'success': 2, 'short_page': 1, 'wrong_parent': 2, 'no_session': 1, 'mixed_providers': 0, 'credit_row': 1, 'zero_row': 1,
        }[case]
        assert [query['First'] for query in metrics['list'] if query['First']] == (
            [] if case in ('no_session', 'mixed_providers') else [10])
        if case == 'success':
            capture = run['mpn']
            assert run['complete'] and capture['status'] == 'COMPLETE'
            assert capture['headers'] == 11
            assert capture['inventory_scope'] == 'debit-nonzero-v1'
            assert capture['detail_source'] == detail_source
            first_source = 'dom' if detail_source == 'dom' else 'json'
            assert [row['source'] for row in capture['rows']] == [first_source, 'json']
            assert [row['amount'] for row in capture['rows']] == ['-1250.501', '-1250.501']
            assert [(entry['kind'], entry['request']['First'])
                    for entry in capture['bindings'] if entry.get('origin') == 'direct-post-v1'] == [
                        ('list', 10), ('detail', 0)]
            with mpn_custody(run, tmp_path):
                pass
            direct_list = next(entry for entry in capture['bindings'] if entry.get('origin') == 'direct-post-v1')
            direct_list.pop('origin')
            direct_detail = next(entry for entry in capture['bindings'] if entry.get('origin') == 'direct-post-v1')
            direct_detail.pop('origin')
            with pytest.raises(MpnSafetyError, match='observed grids cannot resume'):
                with mpn_custody(run, tmp_path):
                    pass
        else:
            assert not run['complete'] and run['mpn']['status'] == 'PARTIAL'

@pytest.mark.parametrize('provider',['current','old','missing_catalog'])
def test_direct_api_continues_before_any_in_year_parent_is_visible(browser, tmp_path, monkeypatch, provider):
    from types import SimpleNamespace
    from coretax_mpn import DIRECT_API_TRANSPORT, MpnSafetyError, mpn_custody
    from coretax_mpn_browser import collect_mpn
    import coretax_mpn_ui as module
    from test_mpn_reference_acquisition import catalog_bytes

    with portal(browser, monkeypatch, direct_case='later_year_parent') as (page, metrics):
        if provider == 'old':
            monkeypatch.setattr('coretax_mpn_ui.SOURCE_PINS', module.CURRENT_SOURCE_PINS)
            monkeypatch.setattr('coretax_mpn_ui.CURRENT_SOURCE_PINS', {'synthetic-other': '0'*64})
        catalog = json.loads(catalog_bytes())
        period = next(group for group in catalog['Payload'] if group['ReferenceDataType'] == 'PERIOD')
        period['Details'].append({**period['Details'][0], 'Code': '01032025',
                                  'CodeDescription': 'Januari - Maret 2025'})
        calls = []
        def get(url, **kwargs):
            calls.append(url)
            return SimpleNamespace(status=503 if provider=='missing_catalog' else 200,
                                   url=url, body=lambda: json.dumps(catalog).encode(), dispose=lambda:None)
        monkeypatch.setattr(page.context.request,'get',get)
        run = scope_run()
        collect_mpn(page, run, tmp_path, direct_api=True)
        capture = run['mpn']
        assert not page.evaluate('Boolean(window.syntheticNext)')
        assert [q['First'] for q in metrics['list'] if q['First']] == [10]
        assert calls == ([] if provider=='old' else [ORIGIN + module.REFERENCE_PATH])
        if provider != 'current':
            assert not run['complete'] and capture['status']=='PARTIAL'
            assert metrics['detail']==[]
            return
        assert capture['rows'][0]['period_label']=='Januari - Maret 2025'
        assert any(b.get('origin')=='adapter-get-v1' for b in capture['bindings'])
        assert run['complete'] and capture['status'] == 'COMPLETE'
        assert capture['headers'] == 11
        assert [row['source'] for row in capture['rows']] == ['json']
        assert not page.evaluate('Boolean(window.syntheticNext)')
        assert [q['First'] for q in metrics['list'] if q['First']] == [10]
        assert len(metrics['detail']) == 1
        with mpn_custody(run, tmp_path):
            pass
        detail = next(b for b in capture['bindings'] if b['kind'] == 'detail')
        detail['request']['Rows'] = 25
        with pytest.raises(MpnSafetyError, match='direct detail query'):
            with mpn_custody(run, tmp_path):
                pass
        detail['request']['Rows'] = 10
        pins = capture['source_pins']
        capture['source_pins'] = {path: ('1' if digest[0]!='1' else '2')+digest[1:]
                                  for path,digest in pins.items()}
        with pytest.raises(MpnSafetyError, match='reviewed provider pair'):
            with mpn_custody(run, tmp_path):
                pass
        capture['source_pins'] = pins
        capture['capture_transport'] = DIRECT_API_TRANSPORT
        with pytest.raises(MpnSafetyError, match='completed observed bootstrap'):
            with mpn_custody(run, tmp_path):
                pass


@pytest.mark.parametrize('additional_html', [False, True])
def test_acquired_catalog_binds_actual_synthetic_browser_before_detail(
        browser, tmp_path, monkeypatch, additional_html):
    from types import SimpleNamespace
    from coretax_mpn import mpn_custody
    from coretax_mpn_browser import collect_mpn
    import coretax_mpn_ui as module
    from test_mpn_reference_acquisition import catalog_bytes
    if additional_html:
        acquire = module.AccountingUI._acquire_reference

        def acquire_with_ambiguous_html(ui, snapshot):
            # A second HTML element makes a strict selector unusable while the
            # retained Document and its connected provider scripts stay intact.
            ui.page.evaluate("() => document.body.append(document.createElement('html'))")
            assert ui.page.locator('html').count() == 2
            return acquire(ui, snapshot)

        monkeypatch.setattr(module.AccountingUI, '_acquire_reference', acquire_with_ambiguous_html)
    with portal(browser, monkeypatch, reference_labels=True) as (page, metrics):
        calls, disposed = [], []
        def get(url, **kwargs):
            calls.append((url, kwargs))
            return SimpleNamespace(status=200, url=url, body=catalog_bytes,
                                   dispose=lambda: disposed.append(True))
        monkeypatch.setattr(page.context.request, 'get', get)
        run = scope_run()
        collect_mpn(page, run, tmp_path)
        assert run['complete'] and run['mpn']['status'] == 'COMPLETE'
        assert len(calls) == 1 and calls[0][0] == ORIGIN + module.REFERENCE_PATH
        assert len(metrics['detail']) == 1 and metrics['unknown'] == 0
        assert disposed == [True]
        binding = next(b for b in run['mpn']['bindings'] if b['kind'] == 'catalog')
        assert binding['origin'] == 'adapter-get-v1'
        with mpn_custody(run, tmp_path):
            pass


def test_real_empty_inventory_can_complete_only_after_unfiltered_owned_response(browser, tmp_path, monkeypatch):
    from coretax_mpn_browser import collect_mpn
    with portal(browser, monkeypatch, empty=True) as (page, metrics):
        run = scope_run()
        collect_mpn(page, run, tmp_path)
        assert run['mpn']['status'] == 'COMPLETE' and run['mpn']['rows'] == []
        assert metrics['detail'] == [] and metrics['unknown'] == 0


def test_original_absent_detail_code_binds_blank_without_rewriting_its_source(browser,tmp_path,monkeypatch):
    from coretax_mpn_browser import collect_mpn
    from test_mpn_catalog_inventory import original_catalog
    with portal(browser,monkeypatch,catalog_response=original_catalog([]),
                parent_detail_codes=['SYNTHETIC-MISSING'],parent_detail_display='') as (page,metrics):
        run=scope_run()
        collect_mpn(page,run,tmp_path)
        assert run['complete'] and run['mpn']['status']=='COMPLETE'
        assert len(metrics['detail'])==1 and metrics['unknown']==0
        binding=next(b for b in run['mpn']['bindings'] if b['kind']=='list')
        raw=json.loads((tmp_path/binding['path']).read_text())
        assert raw['Payload']['Data'][0]['AccountingTypeDetailCode']=='SYNTHETIC-MISSING'


def test_absent_detail_code_cannot_treat_a_nonblank_caption_as_its_source(browser,tmp_path,monkeypatch):
    from coretax_mpn import MpnSafetyError
    from coretax_mpn_browser import collect_mpn
    from test_mpn_catalog_inventory import original_catalog
    with portal(browser,monkeypatch,catalog_response=original_catalog([]),
                parent_detail_codes=['SYNTHETIC-MISSING'],parent_detail_display='SYNTHETIC-MISSING') as (page,metrics):
        run=scope_run()
        with pytest.raises(MpnSafetyError):
            collect_mpn(page,run,tmp_path)
        assert not metrics['detail'] and run['mpn']['status']=='PARTIAL'


def test_different_absent_detail_codes_do_not_manufacture_blank_row_uniqueness(browser,tmp_path,monkeypatch):
    from coretax_mpn_browser import collect_mpn
    from test_mpn_catalog_inventory import original_catalog
    with portal(browser,monkeypatch,catalog_response=original_catalog([]),duplicate_parent='same',
                parent_amounts=('1','1'),parent_detail_codes=['SYNTHETIC-A','SYNTHETIC-B'],
                parent_detail_display='') as (page,metrics):
        run=scope_run()
        collect_mpn(page,run,tmp_path)
        assert run['mpn']['status']=='PARTIAL' and not run['complete']
        assert not metrics['detail']


@pytest.mark.parametrize('details', [[{'Code':'SYNTHETIC-MISSING','ValidTo':'2020-01-01'}],
                                    [{'Code':1}], [{}]])
def test_unproved_detail_catalog_absence_does_not_authorize_a_blank_row(browser,tmp_path,monkeypatch,details):
    from coretax_mpn import MpnSafetyError
    from coretax_mpn_browser import collect_mpn
    from test_mpn_catalog_inventory import original_catalog
    with portal(browser,monkeypatch,catalog_response=original_catalog(details),
                parent_detail_codes=['SYNTHETIC-MISSING'],parent_detail_display='') as (page,metrics):
        run=scope_run()
        with pytest.raises(MpnSafetyError):
            collect_mpn(page,run,tmp_path)
        assert not metrics['detail'] and not run['complete']


def test_nonqualifying_asset_observations_do_not_abort_a_verified_real_capture(browser, tmp_path, monkeypatch):
    from coretax_mpn_browser import collect_mpn
    with portal(browser, monkeypatch, unrelated_sources=True) as (page, metrics):
        run = scope_run()
        collect_mpn(page, run, tmp_path)
        assert run['complete'] and run['mpn']['status'] == 'COMPLETE'
        assert sorted(metrics['unrelated']) == ['POST', 'POST', 'fetch', 'fetch']
        assert len(metrics['detail']) == 1 and metrics['unknown'] == 0


def test_stuck_default_date_filter_never_certifies_empty_or_complete_mpn(browser, tmp_path, monkeypatch):
    from coretax_mpn_browser import collect_mpn
    with portal(browser, monkeypatch, default_stuck=True) as (page, metrics):
        run = scope_run()
        collect_mpn(page, run, tmp_path)
        assert not run['complete'] and run['mpn']['status'] == 'PARTIAL'
        assert metrics['detail'] == []


def test_real_foreign_detail_parent_is_fatal_before_fallback(browser, tmp_path, monkeypatch):
    from coretax_mpn_browser import collect_mpn
    from coretax_mpn import MpnSafetyError
    with portal(browser, monkeypatch, foreign=True) as (page, metrics):
        run = scope_run()
        with pytest.raises(MpnSafetyError):
            collect_mpn(page, run, tmp_path)
        assert not run['complete'] and run['mpn']['status'] != 'COMPLETE'


def test_pending_admitted_reference_cannot_become_complete_at_final_sampling(browser, tmp_path, monkeypatch):
    from coretax_mpn_browser import collect_mpn
    with portal(browser, monkeypatch, pending_catalog=True) as (page, metrics):
        run = scope_run()
        collect_mpn(page, run, tmp_path)
        assert len(metrics['references']) == 2
        assert not run['complete'] and run['mpn']['status'] == 'PARTIAL'


@pytest.mark.parametrize('mode', ['dom', 'json-first'])
def test_unsupported_detail_dom_uses_complete_original_json_through_real_dialog(browser, tmp_path, monkeypatch, mode):
    from coretax_mpn_browser import collect_mpn
    from coretax_mpn import MpnUnsupported
    import coretax_mpn_ui as ui
    original = ui.AccountingUI._table
    rejected = []
    def table(self, owner, headers, count):
        if headers == ui.DETAIL_HEADERS:
            rejected.append(True)
            raise MpnUnsupported('Synthetic incomplete DOM table')
        return original(self, owner, headers, count)
    monkeypatch.setattr(ui.AccountingUI, '_table', table)
    with portal(browser, monkeypatch) as (page, metrics):
        run = scope_run()
        collect_mpn(page, run, tmp_path, detail_source=mode)
        assert run['complete'] and run['mpn']['status'] == 'COMPLETE'
        assert run['mpn']['rows'][0]['source'] == 'json'
        assert run['mpn']['rows'][0]['amount'] == '-1250.501'
        assert len(metrics['detail']) == 1 and metrics['unknown'] == 0
        assert rejected if mode == 'dom' else not rejected


def test_accounting_owner_may_mount_after_document_ready(browser, tmp_path, monkeypatch):
    from coretax_mpn_browser import collect_mpn
    with portal(browser, monkeypatch, delayed_mount=True) as (page, metrics):
        run = scope_run()
        collect_mpn(page, run, tmp_path)
        assert run['complete'] and run['mpn']['status'] == 'COMPLETE'
        assert run['mpn']['rows'][0]['amount'] == '-1250.501'
        assert len(metrics['detail']) == 1 and metrics['unknown'] == 0


@pytest.mark.parametrize('case', ['router_notification', 'grid_after_search', 'delayed_options', 'session_redirect'])
def test_accounting_preparation_follows_owned_async_ui(browser, tmp_path, monkeypatch, case):
    from coretax_mpn_browser import collect_mpn
    with portal(browser, monkeypatch, **{case: True}) as (page, metrics):
        run = scope_run()
        collect_mpn(page, run, tmp_path)
        assert run['complete'] and run['mpn']['status'] == 'COMPLETE'
        assert len(metrics['detail']) == 1 and metrics['unknown'] == 0


@pytest.mark.parametrize('language', ['en-US', 'id-ID'])
def test_full_session_and_asynchronous_real_ui_branch_share_one_complete_capture(browser, tmp_path, monkeypatch, language):
    from coretax_mpn_browser import collect_mpn
    with portal(browser, monkeypatch, session_redirect=True, router_notification=True,
                grid_after_search=True, delayed_options=True, request_language=language) as (page, metrics):
        run = scope_run()
        collect_mpn(page, run, tmp_path)
        assert run['complete'] and run['mpn']['status'] == 'COMPLETE'
        assert metrics['documents'] == 3  # session entry, post-callback ledger, fresh owned capture
        assert len(metrics['detail']) == 1 and metrics['unknown'] == 0


def test_preparation_provider_bytes_cannot_supply_missing_fresh_capture_proof(browser, tmp_path, monkeypatch):
    from coretax_mpn_browser import collect_mpn
    with portal(browser, monkeypatch, withheld_fresh_sources=True) as (page, metrics):
        run = scope_run()
        collect_mpn(page, run, tmp_path)
        assert not run['complete'] and run['mpn']['status'] == 'PARTIAL'
        assert run['mpn']['source_pins'] == {} and run['mpn']['evidence'] == []
        assert metrics['documents'] == 2 and metrics['detail'] == []


def test_session_redirect_during_fresh_capture_remains_fatal_without_retry(browser, tmp_path, monkeypatch):
    from coretax_mpn_browser import collect_mpn
    from coretax_mpn import MpnSafetyError
    with portal(browser, monkeypatch, session_redirect='recurs') as (page, metrics):
        run = scope_run()
        with pytest.raises(MpnSafetyError):
            collect_mpn(page, run, tmp_path)
        assert not run['complete'] and run['mpn']['status'] == 'PARTIAL'
        assert metrics['documents'] in (3, 4) and metrics['detail'] == []
        assert metrics['initiations'] == 2  # Only session preparation and fresh capture; no retry.


def test_owned_capture_keeps_original_size_without_touching_unready_optional_size_control(browser, tmp_path, monkeypatch):
    from coretax_mpn_browser import collect_mpn
    with portal(browser, monkeypatch, delayed_page_size=True) as (page, metrics):
        run = scope_run()
        collect_mpn(page, run, tmp_path)
        assert run['complete'] and run['mpn']['status'] == 'COMPLETE'
        assert {request['Rows'] for request in metrics['list']} == {10}
        assert page.locator('.p-dropdown-panel').count() == 0
        assert len(metrics['detail']) == 1 and metrics['unknown'] == 0


def test_pinned_source_named_detail_action_does_not_require_html_title(browser, tmp_path, monkeypatch):
    from coretax_mpn_browser import collect_mpn
    with portal(browser, monkeypatch, tooltip_action=True) as (page, metrics):
        run = scope_run()
        collect_mpn(page, run, tmp_path)
        assert run['complete'] and run['mpn']['status'] == 'COMPLETE'
        assert len(metrics['detail']) == 1 and metrics['unknown'] == 0


@pytest.mark.parametrize('attribute,value', [('id','DeleteButton'), ('title','Ubah'), ('aria-label','Hapus')])
def test_source_named_detail_action_rejects_contradictory_metadata(browser, tmp_path, monkeypatch, attribute, value):
    from coretax_mpn_browser import collect_mpn
    import coretax_mpn_ui as module
    original = module.AccountingUI._bind_header
    with portal(browser, monkeypatch, tooltip_action=True) as (page, metrics):
        def bind(self, header):
            self.list_owner.locator('button#ViewButton').evaluate(
                '(button, pair) => button.setAttribute(pair[0],pair[1])', [attribute,value])
            return original(self, header)
        monkeypatch.setattr(module.AccountingUI, '_bind_header', bind)
        run = scope_run()
        collect_mpn(page, run, tmp_path)
        assert not run['complete'] and run['mpn']['status'] == 'PARTIAL'
        assert metrics['detail'] == []


def test_owned_detail_dialog_may_mount_after_its_original_response(browser, tmp_path, monkeypatch):
    from coretax_mpn_browser import collect_mpn
    with portal(browser, monkeypatch, tooltip_action=True, delayed_dialog=True) as (page, metrics):
        run = scope_run()
        collect_mpn(page, run, tmp_path)
        assert run['complete'] and run['mpn']['status'] == 'COMPLETE'
        assert len(metrics['detail']) == 1 and metrics['unknown'] == 0


@pytest.mark.parametrize('delay,complete', [(0,True),(1200,True),(None,False)])
def test_inspected_dropdown_close_readiness_precedes_the_next_action(
        browser,tmp_path,monkeypatch,delay,complete):
    import time
    import coretax_mpn_ui as module
    from coretax_mpn_browser import collect_mpn
    if delay is None:
        original_dropdown=module.AccountingUI._dropdown
        def shortened_deadline(self,selector,caption):
            self.preparation_deadline=min(self.preparation_deadline,time.monotonic()+2)
            return original_dropdown(self,selector,caption)
        monkeypatch.setattr(module.AccountingUI,'_dropdown',shortened_deadline)
    with portal(browser,monkeypatch,dropdown_close_delay=delay) as (page,metrics):
        run=scope_run()
        collect_mpn(page,run,tmp_path)
        assert run['complete'] is complete
        assert run['mpn']['status']==('COMPLETE' if complete else 'PARTIAL')
        # The two already-selected No filters need no click; only Debit changes.
        assert page.evaluate('window.syntheticDropdownClicks') == 2
        assert len(metrics['detail'])==(1 if complete else 0)
        assert metrics['unknown']==0


@pytest.mark.parametrize('action', ['open','close'])
def test_inspected_detail_click_does_not_wait_for_unrelated_child_navigation_or_repeat(
        browser,tmp_path,monkeypatch,action):
    from coretax_mpn_browser import collect_mpn
    with portal(browser,monkeypatch,pending_child_navigation=action) as (page,metrics):
        run=scope_run()
        collect_mpn(page,run,tmp_path)
        assert run['complete'] and run['mpn']['status']=='COMPLETE'
        assert len(metrics['detail'])==1 and len(metrics['pending_children'])==1
        assert page.evaluate('window.syntheticActionClicks')==1
        assert metrics['unknown']==0


@pytest.mark.parametrize('delay_ms,complete', [(1500,True),(5500,False)])
def test_single_detail_close_allows_bounded_visibility_completion(
        browser,tmp_path,monkeypatch,delay_ms,complete):
    from coretax_mpn_browser import collect_mpn
    with portal(browser,monkeypatch,dialog_close_delay=delay_ms) as (page,metrics):
        run=scope_run()
        collect_mpn(page,run,tmp_path)
        assert run['complete'] is complete
        assert run['mpn']['status']==('COMPLETE' if complete else 'PARTIAL')
        assert page.evaluate('window.syntheticCloseClicks')==1
        assert len(metrics['detail'])==1 and metrics['unknown']==0


@pytest.mark.parametrize('refusal', ['stop','source'])
def test_hidden_dialog_wait_reconciles_callback_refusal_before_success(
        browser,tmp_path,monkeypatch,refusal):
    from coretax_mpn_browser import collect_mpn
    from coretax_mpn import MpnSafetyError
    from coretax_browser import CaptureCancelled
    import coretax_mpn_ui as module
    active=[]; stopped=[]
    original_bind=module.AccountingUI._bind_header
    with portal(browser,monkeypatch) as (page,metrics):
        def bind(self,header):
            active.append(self)
            return original_bind(self,header)
        monkeypatch.setattr(module.AccountingUI,'_bind_header',bind)
        locator_type=type(page.locator('body'))
        original_wait=locator_type.wait_for
        def waited(locator,*args,**kwargs):
            result=original_wait(locator,*args,**kwargs)
            if active and kwargs.get('state')=='hidden':
                if refusal=='source': active[-1].source_safety=True
                else: stopped.append(True)
            return result
        monkeypatch.setattr(locator_type,'wait_for',waited)
        def stop():
            if stopped: raise CaptureCancelled('SYNTHETIC_STOP')
        run=scope_run()
        with pytest.raises(MpnSafetyError if refusal=='source' else CaptureCancelled):
            collect_mpn(page,run,tmp_path,check_cancel=stop)
        assert not run['complete'] and run['mpn']['status']=='PARTIAL'
        assert len(metrics['detail'])==1


@pytest.mark.parametrize('action', ['open','close'])
def test_owned_detail_reply_survives_post_action_driver_wait_without_a_second_click(
        browser,tmp_path,monkeypatch,action):
    from coretax_mpn_browser import collect_mpn
    from playwright.sync_api import TimeoutError as DriverTimeout
    import coretax_mpn_ui as module
    original_bind=module.AccountingUI._bind_header
    active=[];clicks=[]
    with portal(browser,monkeypatch) as (page,metrics):
        def bind(self,header):
            active.append(self)
            return original_bind(self,header)
        monkeypatch.setattr(module.AccountingUI,'_bind_header',bind)
        locator_type=type(page.locator('body'))
        original_click=locator_type.click
        def delayed_driver_wait(locator,*args,**kwargs):
            target=active and (locator.get_attribute('title')=='Detail Transaksi' if action=='open'
                else 'p-dialog-header-close' in (locator.get_attribute('class') or ''))
            result=original_click(locator,*args,**kwargs)
            if target:
                clicks.append(action)
                # Model the observed driver's failure after its real action,
                # unless the caller disabled that implicit navigation wait.
                if not kwargs.get('no_wait_after',False):
                    raise DriverTimeout('SYNTHETIC_POST_ACTION_NAVIGATION_WAIT')
            return result
        monkeypatch.setattr(locator_type,'click',delayed_driver_wait)
        run=scope_run()
        collect_mpn(page,run,tmp_path)
        assert run['complete'] and run['mpn']['status']=='COMPLETE'
        assert clicks==[action] and len(metrics['detail'])==1


@pytest.mark.parametrize('action', ['open','close'])
@pytest.mark.parametrize('delay_ms,complete', [(1500,True),(5500,False)])
def test_inspected_detail_action_has_a_bounded_dispatch_budget_without_repeating(
        browser,tmp_path,monkeypatch,action,delay_ms,complete):
    from coretax_mpn_browser import collect_mpn
    import coretax_mpn_ui as module
    original_bind=module.AccountingUI._bind_header
    active=[];calls=[]
    with portal(browser,monkeypatch) as (page,metrics):
        def bind(self,header):
            active.append(self)
            return original_bind(self,header)
        monkeypatch.setattr(module.AccountingUI,'_bind_header',bind)
        locator_type=type(page.locator('body'))
        original_click=locator_type.click
        def slow_dispatch(locator,*args,**kwargs):
            target=active and (locator.get_attribute('title')=='Detail Transaksi' if action=='open'
                else 'p-dialog-header-close' in (locator.get_attribute('class') or ''))
            if target:
                calls.append(action)
                locator.evaluate('''(button,delay) => {
                    window.syntheticDispatchClicks=0;
                    button.addEventListener('click',() => {
                        window.syntheticDispatchClicks++;
                        const until=performance.now()+delay;
                        while(performance.now()<until) {}
                    },{capture:true,once:true});
                }''',delay_ms)
            return original_click(locator,*args,**kwargs)
        monkeypatch.setattr(locator_type,'click',slow_dispatch)
        run=scope_run()
        collect_mpn(page,run,tmp_path)
        assert run['complete'] is complete
        assert run['mpn']['status']==('COMPLETE' if complete else 'PARTIAL')
        assert calls==[action] and page.evaluate('window.syntheticDispatchClicks')==1
        assert len(metrics['detail'])==1 and metrics['unknown']==0


@pytest.mark.parametrize('action', ['open','close'])
def test_detail_click_exception_reconciles_callback_pumped_source_safety_before_partial(
        browser,tmp_path,monkeypatch,action):
    from coretax_mpn_browser import collect_mpn
    from coretax_mpn import MpnSafetyError
    from playwright.sync_api import TimeoutError as DriverTimeout
    import coretax_mpn_ui as module
    original_bind=module.AccountingUI._bind_header
    active=[];clicks=[]
    with portal(browser,monkeypatch) as (page,metrics):
        def bind(self,header):
            active.append(self)
            return original_bind(self,header)
        monkeypatch.setattr(module.AccountingUI,'_bind_header',bind)
        locator_type=type(page.locator('body'))
        original_click=locator_type.click
        def failed_click(locator,*args,**kwargs):
            target=active and (locator.get_attribute('title')=='Detail Transaksi' if action=='open'
                else 'p-dialog-header-close' in (locator.get_attribute('class') or ''))
            result=original_click(locator,*args,**kwargs)
            if target:
                clicks.append(action)
                active[-1].source_safety=True
                raise DriverTimeout('SYNTHETIC_POST_CLICK_TIMEOUT')
            return result
        monkeypatch.setattr(locator_type,'click',failed_click)
        run=scope_run()
        with pytest.raises(MpnSafetyError):
            collect_mpn(page,run,tmp_path)
        assert clicks==[action]
        assert not run['complete'] and run['mpn']['status']=='PARTIAL'


def test_inspected_body_overlay_binds_only_after_owned_detail_action(browser, tmp_path, monkeypatch):
    from coretax_mpn_browser import collect_mpn
    with portal(browser, monkeypatch, tooltip_action=True, body_dialog=True) as (page, metrics):
        run = scope_run()
        collect_mpn(page, run, tmp_path)
        assert run['complete'] and run['mpn']['status'] == 'COMPLETE'
        assert len(metrics['detail']) == 1
        assert page.locator('body>.p-dialog-mask').count() == 0


def test_existing_visible_dialog_refuses_detail_action(browser, tmp_path, monkeypatch):
    from coretax_mpn_browser import collect_mpn
    with portal(browser, monkeypatch, tooltip_action=True, existing_dialog=True) as (page, metrics):
        run = scope_run()
        collect_mpn(page, run, tmp_path)
        assert not run['complete'] and run['mpn']['status'] == 'PARTIAL'
        assert metrics['detail'] == []


@pytest.mark.parametrize('distinct', [True,False])
def test_parent_identity_includes_observed_accounting_type_captions(browser, tmp_path, monkeypatch, distinct):
    from coretax_mpn_browser import collect_mpn
    with portal(browser, monkeypatch, duplicate_parent='distinct' if distinct else 'ambiguous') as (page, metrics):
        run = scope_run()
        collect_mpn(page, run, tmp_path)
        assert (run['mpn']['status'] == 'COMPLETE') is distinct
        assert len(metrics['detail']) == (2 if distinct else 0)


def test_parent_identity_binds_literal_reference_caption_when_other_columns_repeat(browser, tmp_path, monkeypatch):
    from coretax_mpn_browser import collect_mpn
    with portal(browser, monkeypatch, duplicate_parent='distinct-reference') as (page, metrics):
        run = scope_run()
        collect_mpn(page, run, tmp_path)
        assert run['complete'] and run['mpn']['status'] == 'COMPLETE'
        assert len(metrics['detail']) == 2


def test_different_hidden_references_do_not_disambiguate_the_same_rendered_tax_caption(browser, tmp_path, monkeypatch):
    from coretax_mpn_browser import collect_mpn
    with portal(browser, monkeypatch, duplicate_parent='distinct-reference', reference_type='ICT_RCIT') as (page, metrics):
        run = scope_run()
        collect_mpn(page, run, tmp_path)
        assert not run['complete'] and run['mpn']['status'] == 'PARTIAL'
        assert metrics['detail'] == []


@pytest.mark.parametrize('amounts', [('1250','2500'),('1','-2500'),
    ('999999999999999','-999999999999999')])
def test_same_parent_captions_require_exact_unique_visible_integer_tuples(browser, tmp_path, monkeypatch, amounts):
    from coretax_mpn_browser import collect_mpn
    with portal(browser,monkeypatch,duplicate_parent='ambiguous',reference_type='ICT_RCIT',
                parent_amounts=amounts) as (page,metrics):
        run=scope_run()
        collect_mpn(page,run,tmp_path)
        assert run['complete'] and run['mpn']['status']=='COMPLETE'
        assert run['mpn']['headers']==2 and len(metrics['detail'])==2
        assert len({q['RecordId'] for q in metrics['detail']})==2
        assert metrics['unknown']==0


@pytest.mark.parametrize('amounts', [('1250','1250.0'),('1250.01','2500'),
    ('1000000000000000','2500')])
def test_same_or_unproved_parent_numeric_tuples_remain_partial_before_actions(browser, tmp_path, monkeypatch, amounts):
    from coretax_mpn_browser import collect_mpn
    with portal(browser,monkeypatch,duplicate_parent='ambiguous',reference_type='ICT_RCIT',
                parent_amounts=amounts) as (page,metrics):
        run=scope_run()
        collect_mpn(page,run,tmp_path)
        assert not run['complete'] and run['mpn']['status']=='PARTIAL'
        assert metrics['detail']==[]


@pytest.mark.parametrize('mutation', ['selected','peer','reordered'])
def test_all_repeated_parent_numbers_are_reconciled_before_any_detail_action(browser, tmp_path, monkeypatch, mutation):
    from coretax_mpn_browser import collect_mpn
    from coretax_mpn import MpnSafetyError
    import coretax_mpn_ui as module
    original=module.AccountingUI._bind_header
    with portal(browser,monkeypatch,duplicate_parent='ambiguous',reference_type='ICT_RCIT',
                parent_amounts=('1250','2500')) as (page,metrics):
        def changed(self,header):
            body=self.list_owner.locator('tbody')
            if mutation=='reordered':
                body.evaluate('(body)=>[...body.children].reverse().forEach(row=>body.append(row))')
            else:
                body.locator('tr').nth(0 if mutation=='selected' else 1).locator('td').nth(10).evaluate(
                    "cell=>cell.textContent='999,00'")
            return original(self,header)
        monkeypatch.setattr(module.AccountingUI,'_bind_header',changed)
        run=scope_run()
        with pytest.raises(MpnSafetyError):
            collect_mpn(page,run,tmp_path)
        assert not run['complete'] and run['mpn']['status']=='PARTIAL'
        assert metrics['detail']==[]


@pytest.mark.parametrize('contradiction', ['tin','cancelled'])
@pytest.mark.parametrize('reference_type', ['ICT_RCIT',None])
def test_contradictory_participating_source_peer_is_fatal_before_first_detail(
        browser,tmp_path,monkeypatch,contradiction,reference_type):
    from coretax_mpn_browser import collect_mpn
    from coretax_mpn import MpnSafetyError
    with portal(browser,monkeypatch,duplicate_parent='ambiguous',reference_type=reference_type,
                parent_amounts=('1250','2500'),contradictory_parent=contradiction) as (page,metrics):
        run=scope_run()
        with pytest.raises(MpnSafetyError):
            collect_mpn(page,run,tmp_path)
        assert not run['complete'] and run['mpn']['status']=='PARTIAL'
        assert metrics['detail']==[]


@pytest.mark.parametrize('unsupported_first', [True,False])
@pytest.mark.parametrize('changed', ['number','caption'])
def test_unproved_peer_cannot_hide_another_peers_known_visible_contradiction(
        browser,tmp_path,monkeypatch,unsupported_first,changed):
    from coretax_mpn_browser import collect_mpn
    from coretax_mpn import MpnSafetyError
    import coretax_mpn_ui as module
    original=module.AccountingUI._bind_header
    amounts=('1250.01','2500') if unsupported_first else ('1250','2500.01')
    with portal(browser,monkeypatch,duplicate_parent='ambiguous',reference_type='ICT_RCIT',
                parent_amounts=amounts) as (page,metrics):
        def changed_peer(self,header):
            self.list_owner.locator('tbody tr').nth(1 if unsupported_first else 0).locator('td').nth(
                10 if changed=='number' else 3).evaluate("cell=>cell.textContent='999'")
            return original(self,header)
        monkeypatch.setattr(module.AccountingUI,'_bind_header',changed_peer)
        run=scope_run()
        with pytest.raises(MpnSafetyError):
            collect_mpn(page,run,tmp_path)
        assert not run['complete'] and run['mpn']['status']=='PARTIAL'
        assert metrics['detail']==[]


def test_owned_catalog_can_finish_before_first_parent_binding_and_is_retained(browser, tmp_path, monkeypatch):
    from coretax_mpn_browser import collect_mpn
    from coretax_mpn import mpn_custody
    import coretax_mpn_ui as module
    original = module.AccountingUI._freeze_catalog
    with portal(browser, monkeypatch, pending_catalog=True, parent_detail_display='') as (page, metrics):
        served = []
        def freeze(self):
            if not served:
                served.append(True)
                metrics['references'][-1].fulfill(content_type='application/json',body=json.dumps({
                    'IsSuccessful':True,'Payload':[{'ReferenceDataType':name,'Checksum':'synthetic-version','Details':[]}
                    for name in ('ACCOUNTING_TYPE','ACCOUNTING_TYPE_DETAIL','REVENUE_CHART_OF_ACCOUNTS_6_DIGITS_SEGMENT','PERIOD')]}))
            return original(self)
        monkeypatch.setattr(module.AccountingUI, '_freeze_catalog', freeze)
        run = scope_run()
        collect_mpn(page, run, tmp_path)
        assert run['complete'] and run['mpn']['status'] == 'COMPLETE'
        assert sum(binding['kind']=='catalog' for binding in run['mpn']['bindings']) == 1
        with mpn_custody(run,tmp_path):
            pass


def test_parent_binding_uses_dom_snapshot_after_catalog_labels_finish(browser, tmp_path, monkeypatch):
    from coretax_mpn_browser import collect_mpn
    import coretax_mpn_ui as module
    original = module.AccountingUI._freeze_catalog
    with portal(browser, monkeypatch, pending_catalog=True, parent_detail_display='') as (page, metrics):
        def freeze(self):
            code = self.list_snapshot['rows'][0]['PeriodCode']
            metrics['references'][-1].fulfill(content_type='application/json',body=json.dumps({
                'IsSuccessful':True,'Payload':[{'ReferenceDataType':name,'Checksum':'synthetic-version',
                    'Details':[{'Code':code,'CodeDescription':'SYNTHETIC PERIOD','AppLanguageId':'id-ID','ValidTo':None}]
                        if name=='PERIOD' else []}
                for name in ('ACCOUNTING_TYPE','ACCOUNTING_TYPE_DETAIL','REVENUE_CHART_OF_ACCOUNTS_6_DIGITS_SEGMENT','PERIOD')]}))
            result = original(self)
            assert self.catalog[code] == 'SYNTHETIC PERIOD'
            self.list_owner.locator('tbody tr td').nth(16).evaluate(
                "cell => cell.textContent='SYNTHETIC PERIOD'")
            return result
        monkeypatch.setattr(module.AccountingUI, '_freeze_catalog', freeze)
        run = scope_run()
        collect_mpn(page, run, tmp_path)
        assert run['complete'] and run['mpn']['status'] == 'COMPLETE'
        assert len(metrics['detail']) == 1


@pytest.mark.parametrize('direct_api', [False, True])
def test_search_cardinality_refusal_retains_private_body_not_evidence(browser, tmp_path, monkeypatch, direct_api):
    from coretax_mpn_browser import collect_mpn
    from coretax_mpn import mpn_custody
    from spt_desktop import diagnostics
    from test_diagnostics import records
    header, _ = payment_source()
    raw = snapshot([header], total=7)['raw']
    job = tmp_path / 'job'
    job.mkdir()
    with portal(browser, monkeypatch) as (page, metrics):
        def mismatch(route):
            posted = route.request.post_data_json
            if any(rule.get('PropertyName') == 'TransactionType' for rule in posted['Filters']):
                route.fulfill(body=raw, content_type='application/json')
            else:
                route.fallback()
        page.route('**/accounting/api/taxpayeraccounting/list', mismatch)
        run = scope_run()
        with diagnostics.session(tmp_path / 'log', 'worker') as log:
            collect_mpn(page, run, job, direct_api=direct_api)
            assert log.flush()
        value = run['mpn']
        assert value['status'] == 'PARTIAL' and not run['complete']
        assert not value['evidence'] and not value['bindings'] and not value['rows']
        assert not metrics['detail']
        rejected = job / 'mpn' / value['attempt'] / 'rejected-cardinality'
        assert (rejected / 'response.json').read_bytes() == raw
        receipt = json.loads((rejected / 'receipt.json').read_text(encoding='utf-8'))
        assert receipt['sha256'] == hashlib.sha256(raw).hexdigest()
        event, = [e for e in records(tmp_path / 'log') if e['event'] == 'mpn.observer_refused']
        assert event['mpn_response_action'] == 'preparation'
        assert event['mpn_response_total'] == 7 and event['mpn_actual_rows'] == 1
        assert event['mpn_rejected_retention'] == 'saved'
        # Diagnostic body must be irrelevant to held validated evidence.
        with mpn_custody(run, job):
            pass


@pytest.mark.parametrize('case', ['api_multi', 'legacy', 'final_short', 'foreign', 'extra_filter', 'ineffective'])
def test_observed_dated_search_short_page_is_preparation_only(browser, tmp_path, monkeypatch, case):
    from coretax_mpn_browser import collect_mpn
    from coretax_mpn import MpnSafetyError, mpn_custody
    from spt_desktop import diagnostics
    from test_diagnostics import records
    direct = case == 'api_multi'
    header, _ = payment_source()
    parents = [dict(header, RecordId=f'00000000-0000-4000-8000-{i + 200:012d}') for i in range(7)]
    if case == 'foreign':
        parents[0]['TaxpayerAggregateIdentifier'] = '00000000-0000-4000-8000-000000000999'
    raw = snapshot(parents, total=10)['raw']
    # Explicit null Index; retain exactly the observed response cardinality.
    payload = json.loads(raw)
    payload['Payload']['Index'] = None
    raw = json.dumps(payload).encode()
    variant = case if case in ('extra_filter', 'ineffective') else 'valid'
    job = tmp_path / 'job'
    job.mkdir()
    with portal(browser, monkeypatch, default_stuck=True, transaction_date_clear=variant,
                direct_case='success' if direct else None) as (page, metrics):
        queries = []
        def mismatch(route):
            posted = route.request.post_data_json
            names = {rule['PropertyName'] for rule in posted['Filters']}
            if 'TransactionType' in names and ('TransactionDate' in names or case == 'final_short'):
                queries.append(names)
                route.fulfill(body=raw, content_type='application/json')
            else:
                route.fallback()
        page.route('**/accounting/api/taxpayeraccounting/list', mismatch)
        run = scope_run()
        with diagnostics.session(tmp_path / 'log', 'worker') as log:
            if case == 'foreign':
                with pytest.raises(MpnSafetyError):
                    collect_mpn(page, run, job, direct_api=direct)
            else:
                collect_mpn(page, run, job, direct_api=direct)
            assert log.flush()
        value = run['mpn']
        events = records(tmp_path / 'log')
        prep = [e for e in events if e['event'] == 'mpn.preparation_short_page']
        if case in ('foreign', 'extra_filter'):
            assert not prep
            assert page.evaluate('window.syntheticDateClicks') == 0
        else:
            assert prep and all(e['mpn_actual_rows'] == 7 and e['mpn_response_total'] == 10 for e in prep)
            assert page.evaluate('window.syntheticDateClicks') == 1
            private = job / 'mpn' / value['attempt'] / 'preparation-cardinality'
            assert (private / 'response.json').read_bytes() == raw
            assert page.evaluate('window.syntheticSearchClicks') == 2
        if case in ('api_multi', 'legacy'):
            assert run['complete'] and value['status'] == 'COMPLETE'
            assert value['headers'] == (11 if direct else 1)
            assert all('TransactionDate' not in {f['PropertyName'] for f in item['request']['Filters']}
                       for item in value['bindings'] if item['kind'] == 'list')
            assert all('preparation-cardinality' not in item['path'] for item in value['evidence'])
            with mpn_custody(run, job):
                pass
            pages = [e for e in events if e['event'] == 'mpn.inventory_page_cardinality']
            assert [e['mpn_request_first'] for e in pages] == ([0, 10] if direct else [0])
        else:
            assert not run['complete'] and value['status'] == 'PARTIAL'
            assert not value['rows'] and not metrics['detail']
            if case == 'final_short':
                # The unfiltered first short page is now a candidate, not
                # preparation evidence or a proof of completeness.
                tail, = [b for b in value['bindings'] if b.get('terminal_role') == 'rounded-tail-v1']
                assert (job / tail['path']).read_bytes() == raw
                assert not any(b.get('terminal_role') == 'empty-probe-v1' for b in value['bindings'])
                assert not value['inventory_complete']
                assert any('TransactionDate' not in names for names in queries)
            else:
                assert not value['evidence']

@pytest.mark.parametrize('direct_api', [False, True])
def test_rounded_short_terminal_uses_one_owned_empty_probe(browser, tmp_path, monkeypatch, direct_api):
    from coretax_mpn_browser import collect_mpn
    from coretax_mpn import mpn_custody, TERMINAL_PROBE_ORIGIN
    from spt_desktop import diagnostics
    from test_diagnostics import records
    job = tmp_path / 'job'
    job.mkdir()
    with portal(browser, monkeypatch, rounded_terminal=True) as (page, metrics):
        run = scope_run()
        with diagnostics.session(tmp_path / 'log', 'worker') as log:
            collect_mpn(page, run, job, direct_api=direct_api)
            assert log.flush()
        assert run['complete'] and run['mpn']['status'] == 'COMPLETE'
        assert run['mpn']['headers'] == 13 and len(run['mpn']['rows']) == 1
        assert [q['First'] for q in metrics['list'] if q['First']] == [10, 20]
        assert metrics['unknown'] == 0 and len(metrics['detail']) == 1
        bindings = run['mpn']['bindings']
        tail = next(b for b in bindings if b.get('terminal_role') == 'rounded-tail-v1')
        assert tail.get('origin') == ('direct-post-v1' if direct_api else None)
        probe = bindings[-1]
        assert probe['terminal_role'] == 'empty-probe-v1' and probe['origin'] == TERMINAL_PROBE_ORIGIN
        assert sum(b.get('origin') == TERMINAL_PROBE_ORIGIN for b in bindings) == 1
        with mpn_custody(run, job):
            pass
        events = [e for e in records(tmp_path / 'log') if e['event'] == 'mpn.terminal_probe_verified']
        assert len(events) == 1 and events[0]['mpn_request_first'] == 20

@pytest.mark.parametrize('direct_api', [False, True])
def test_nonempty_terminal_probe_refuses_without_certifying_inventory(browser, tmp_path, monkeypatch, direct_api):
    from coretax_mpn_browser import collect_mpn
    from coretax_mpn import MpnSafetyError, mpn_custody
    from spt_desktop import diagnostics
    from test_diagnostics import records
    job = tmp_path / 'job'
    job.mkdir()
    with portal(browser, monkeypatch, rounded_terminal='nonempty') as (page, metrics):
        run = scope_run()
        with diagnostics.session(tmp_path / 'log', 'worker') as log:
            with pytest.raises(MpnSafetyError):
                collect_mpn(page, run, job, direct_api=direct_api)
            assert log.flush()
        assert not run['complete'] and run['mpn']['status'] == 'PARTIAL'
        assert not run['mpn']['inventory_complete']
        assert run['mpn']['headers'] == 13
        assert [q['First'] for q in metrics['list'] if q['First']] == [10, 20]
        assert not any(b.get('terminal_role') == 'empty-probe-v1' for b in run['mpn']['bindings'])
        with mpn_custody(run, job):
            pass
        event, = [e for e in records(tmp_path / 'log') if e['event'] == 'mpn.terminal_probe_refused']
        assert event['mpn_actual_rows'] == 1 and event['mpn_expected_rows'] == 0

@pytest.mark.parametrize('configuration', ['default','rollback50','rollback10','invalid'])
def test_production_direct_page_size_selection_and_rollback(browser,tmp_path,monkeypatch,configuration):
    from coretax_mpn import mpn_custody
    from coretax_mpn_browser import collect_mpn
    with portal(browser,monkeypatch,direct_case='success',delayed_page_size=True,
                size50=configuration=='rollback50',
                size100=configuration=='default',
                native_bootstrap=configuration=='default',
                page_size_label_delay=1250 if configuration=='default' else 0) as (page,metrics):
        if configuration=='default':
            monkeypatch.delenv('SPT_MPN_DIRECT_PAGE_SIZE',raising=False)
            from types import SimpleNamespace
            from test_mpn_reference_acquisition import catalog_bytes
            catalog = catalog_bytes()
            monkeypatch.setattr(page.context.request, 'get', lambda url, **kwargs:
                SimpleNamespace(status=200, url=url, body=lambda: catalog, dispose=lambda: None))
        elif configuration in ('rollback50','rollback10'):
            monkeypatch.setenv('SPT_MPN_DIRECT_PAGE_SIZE','50' if configuration=='rollback50' else '10')
        elif configuration=='invalid':
            monkeypatch.setenv('SPT_MPN_DIRECT_PAGE_SIZE','25')
        run=scope_run()
        from spt_desktop import diagnostics
        from test_diagnostics import records
        with diagnostics.session(tmp_path/'log','worker') as log:
            collect_mpn(page,run,tmp_path,direct_api=True)
            assert log.flush()
        if configuration=='invalid':
            assert not run['complete'] and not run['mpn']['evidence']
            return
        assert run['complete'], [e for e in records(tmp_path/'log') if e['event'] in ('mpn.capture_failed','mpn.observer_refused')]
        expected_size={'default':100,'rollback50':50,'rollback10':10}[configuration]
        expected_firsts={'default':[0,100,200],'rollback50':[0,50,100],
                         'rollback10':[0,10]}[configuration]
        expected_headers={'default':105,'rollback50':53,'rollback10':11}[configuration]
        lists=[b for b in run['mpn']['bindings'] if b['kind']=='list']
        assert {b['request']['Rows'] for b in lists}=={expected_size}
        assert [b['request']['First'] for b in lists]==expected_firsts
        assert run['mpn']['headers']==expected_headers
        expected_rows={'default':3,'rollback50':2,'rollback10':2}[configuration]
        assert len(run['mpn']['rows'])==expected_rows
        if configuration=='default':
            from coretax_mpn import DIRECT_BOOTSTRAP_ORIGIN, MpnSafetyError, validate_mpn
            indices=sorted(occ['header_index'] for entry in run['mpn']['provenance']
                           for occ in entry['occurrences'])
            assert indices==[0,50,99]
            bootstrap=next(b for b in lists if b.get('origin')==DIRECT_BOOTSTRAP_ORIGIN)
            assert lists[0] is bootstrap
            assert bootstrap['request']['Rows']==100 and bootstrap['request']['LanguageId']=='id-ID'
            assert {query['Rows'] for query in metrics['list']}=={100}
        with mpn_custody(run,tmp_path):
            pass
        if configuration=='default':
            changed=deepcopy(run)
            bootstrap=next(b for b in changed['mpn']['bindings']
                           if b.get('origin')==DIRECT_BOOTSTRAP_ORIGIN)
            bootstrap['request']['Rows']=50
            with pytest.raises(MpnSafetyError):
                validate_mpn(changed)


@pytest.mark.parametrize('row_count', [0,7])
@pytest.mark.parametrize('probe_case', ['empty','missing','nonempty'])
def test_direct_bootstrap_rounded_first_page_requires_empty_probe(
        browser,tmp_path,monkeypatch,row_count,probe_case):
    from coretax_mpn import (DIRECT_BOOTSTRAP_ORIGIN, TERMINAL_PROBE_ORIGIN,
                             MpnSafetyError, mpn_custody)
    from coretax_mpn_browser import collect_mpn
    header,_=payment_source()
    rows=[]
    for index in range(row_count):
        row=deepcopy(header)
        row['RecordId']=f'00000000-0000-4000-8000-{300+index:012d}'
        row['PeriodCode']='01012024'
        row['TransactionNumber']=f'SYNTHETIC-ROUNDED-{index}'
        rows.append(row)
    def packet(data,total):
        return snapshot(data,total=total)['raw'].replace(
            b'"Payload":{', b'"Payload":{"Index":null,', 1)
    calls=[]
    with portal(browser,monkeypatch,direct_case='success',
                native_bootstrap=True) as (page,metrics):
        monkeypatch.delenv('SPT_MPN_DIRECT_PAGE_SIZE',raising=False)
        def route(route):
            q=route.request.post_data_json
            if q['Rows'] != 100:
                route.fallback()
                return
            assert q['LanguageId']=='id-ID'
            assert route.request.all_headers().get('authorization')=='Bearer SYNTHETIC_MPN_TOKEN'
            calls.append((q['First'],q['Rows']))
            if q['First']==0:
                route.fulfill(body=packet(rows,100),content_type='application/json')
            else:
                assert q['First']==100
                if probe_case=='missing':
                    route.abort()
                else:
                    probe_rows=[header] if probe_case=='nonempty' else []
                    route.fulfill(body=packet(probe_rows,200),content_type='application/json')
        page.route('**/accounting/api/taxpayeraccounting/list',route)
        run=scope_run()
        job=tmp_path/'job'
        job.mkdir()
        if probe_case=='nonempty':
            with pytest.raises(MpnSafetyError):
                collect_mpn(page,run,job,direct_api=True)
        else:
            collect_mpn(page,run,job,direct_api=True)
        value=run['mpn']
        assert calls==[(0,100),(100,100)]
        if probe_case=='empty':
            assert run['complete'] and value['status']=='COMPLETE'
            assert value['headers']==row_count and len(value['rows'])==0
            roles=[(b.get('origin'),b.get('terminal_role'))
                   for b in value['bindings'] if b['kind']=='list']
            assert roles==[(DIRECT_BOOTSTRAP_ORIGIN,'rounded-tail-v1'),
                           (TERMINAL_PROBE_ORIGIN,'empty-probe-v1')]
            with mpn_custody(run,job):
                pass
            changed=deepcopy(run)
            changed['mpn']['bindings'].pop()
            changed['mpn']['evidence'].pop()
            with pytest.raises((MpnSafetyError,ValueError)):
                with mpn_custody(changed,job):
                    pass
        else:
            assert not run['complete'] and value['status']=='PARTIAL'
            assert not any(b.get('terminal_role')=='empty-probe-v1'
                           for b in value['bindings'])
