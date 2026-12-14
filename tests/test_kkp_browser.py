"""Exercise the KKP UI boundary with a fully synthetic routed Edge frame."""
from collections import Counter
import json
import time

import pytest

from support_isolated_browser import browser as browser, context as context
from spt_desktop import kkp_browser
from spt_desktop.controller import JobController, parse_event
from spt_desktop.kkp_browser import WorkingPaperPage, run_confirmed_batch
from spt_desktop.kkp_plan import KkpRefused, parse_input, preview_digest, verify_created


_CASE = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/'
         'case-pinned-components/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa')
_FRAME = ('https://coretax.intranet.pajak.go.id/case-components-working-paper/id-ID/'
          'working-paper/closing-conference/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
          '?componentId=cccccccc-cccc-cccc-cccc-cccccccccccc')
_FORM = ('https://coretax.intranet.pajak.go.id/case-components-working-paper/id-ID/'
         'working-paper/create-working-paper/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
         '?componentId=cccccccc-cccc-cccc-cccc-cccccccccccc')
_HOST = ('<csm-case-pinned-components><iframe class="connector-iframe" src="{frame}" '
         'componentrecordid="cccccccc-cccc-cccc-cccc-cccccccccccc"></iframe></csm-case-pinned-components>')
_UNIFIKASI_WORKSHEET = 'Kertas Kerja Pemotongan Pajak'
_UNIFIKASI_OBJECTS = ['Pajak Penghasilan Pasal 23', 'Pajak Penghasilan Pasal 4 Ayat (2) Final',
                     'Pajak Penghasilan Pasal 26']
_UNIFIKASI_FIXTURE = '<script>window.unifikasiFixture = ' + json.dumps({
    'tax': 'SPT Masa PPh Unifikasi', 'worksheet': _UNIFIKASI_WORKSHEET, 'objects': _UNIFIKASI_OBJECTS,
}) + '</script>'
_COMPONENT = '''
<style>
  p-dropdown, p-table, cswp-wp-creation {display:block} [hidden]{display:none!important}
  .p-dropdown-trigger {width:2em;min-height:1em}
</style>
<button id="createWorkingPaper">Buat Kertas Kerja</button>
<p-table class="ct-ovw-custom-table">
  <table><thead>
      <tr><th></th><th>Proses Bisnis</th><th>Pemilik Kertas Kerja</th>
        <th>Jenis Surat Pemberitahuan Pajak</th><th>Masa Pajak</th>
        <th>Jenis Kertas Kerja Pemeriksaan</th><th>Jenis Objek Pajak</th></tr>
      <tr><th></th><th>Semua</th><th></th><th>Semua</th><th>Semua</th><th>Semua</th><th>Semua</th></tr>
    </thead><tbody></tbody></table>
  <span class="p-paginator-current">Menampilkan 0 sampai 0 dari 0 entri</span>
</p-table>
<cswp-wp-creation hidden></cswp-wp-creation>
<script>
const list = document.querySelector('p-table');
const open = document.querySelector('button');
const creation = document.querySelector('cswp-wp-creation');
const listUrl = location.href;
const formUrl = listUrl.replace('/closing-conference/', '/create-working-paper/');
const rows = window.shortVerifier ? [] : (
  window.verificationFixtureRows ?? JSON.parse(localStorage.getItem('kkp-test-rows') ?? '[]')
);
window.clicks = 0;
window.formOpens = 0;
window.worksheetFilters = 0;
window.taxFilters = 0;
window.panelsAtObjectOpen = [];
window.worksheetSelectionAttempts = 0;
const values = {
  TaxReturnType: [
    window.worksheetExitAnimation ? 'SPT PPh Badan Rupiah' : 'SPT Masa PPN',
    ...(window.mixedCatalogTypes ? ['SPT PPh Badan Rupiah'] : []),
    ...(window.catalogDolarFixture ? ['SPT Pajak Penghasilan Badan Dolar'] : []),
    ...(window.pph21TaxCaption ? ['SPT Masa  PPh Pasal 21/26'] : []),
    ...(window.pph21Duplicate ? ['SPT Masa PPh Pasal 21/26'] : []),
    ...(window.unifikasiFixture ? [window.unifikasiFixture.tax] : [])
  ],
  TaxPeriod: ['Januari - Desember 2025', 'Januari 2025', 'Februari 2025', 'Maret 2025'],
  WorkingPaperType: window.unifikasiFixture ? [window.unifikasiFixture.worksheet] :
    window.pph21WorksheetFixture ? ['Kertas Kerja Pemotongan Pajak'] :
      ['Kertas Kerja Pajak Pertambahan Nilai', 'Jenis lain'],
  TaxObjectType: window.unifikasiFixture ? window.unifikasiFixture.objects :
    window.pph21WorksheetFixture ? ['Pajak Penghasilan Pasal 21'] : ['Objek satu', 'Objek dua'],
  WorkingPaperOwner: ['Audit']
};
function closeForm() {
  history.pushState(null, '', listUrl);
  creation.replaceChildren();
  creation.hidden = true;
  open.hidden = false;
  list.hidden = false;
}
function renderRows() {
  const tbody = list.querySelector('tbody');
  tbody.replaceChildren();
  for (const values of rows) {
    const row = tbody.insertRow();
    for (const value of values) row.insertCell().textContent = value;
  }
  if (rows.length) list.querySelector('.p-paginator-current').textContent =
     'Menampilkan 1 sampai ' + rows.length + ' dari ' + rows.length + ' entri';
}
renderRows();
function dropdown(id, options) {
  const box = document.createElement('p-dropdown');
  box.id = id;
  box.innerHTML = '<span class="p-dropdown-label">Pilih</span>' +
    '<div role="button" class="p-dropdown-trigger">▼</div>';
  if (id === 'TaxReturnType' && window.pph21TaxCaption)
    box.querySelector('.p-dropdown-label').style.whiteSpace = 'pre';
  const trigger = box.querySelector('.p-dropdown-trigger');
  function closePanel(panel) {
    if (id !== 'WorkingPaperType' || !window.worksheetExitAnimation) {
      panel.remove();
      return;
    }
    const exiting = panel.cloneNode(true);
    box.append(exiting);
    setTimeout(() => panel.remove(), 450);
    setTimeout(() => exiting.remove(), 900);
  }
  trigger.addEventListener('click', () => {
    const old = box.querySelector('.p-dropdown-panel');
    if (old) { closePanel(old); return; }
    if (window.worksheetExitAnimation && id === 'TaxObjectType') {
      window.panelsAtObjectOpen.push(
        creation.querySelectorAll('#WorkingPaperType .p-dropdown-panel').length);
    }
    const panel = document.createElement('div');
    panel.className = 'p-dropdown-panel';
    if (['TaxReturnType', 'TaxPeriod', 'TaxObjectType'].includes(id) ||
        (id === 'WorkingPaperType' && window.catalogCaptionVariants))
      panel.innerHTML = '<input class="p-dropdown-filter">';
    const listbox = document.createElement('ul');
    listbox.setAttribute('role', 'listbox');
    // A dependent object panel opened before its list arrived keeps that
    // stale (empty) list, even when filtered, until it is reopened.
    const loaded = id !== 'TaxObjectType' || !window.deferObjectOptions ||
      Date.now() >= (window.objectsReadyAt ?? 0) ? options : [];
    function show(query) {
      listbox.replaceChildren();
      const source = window.catalogCaptionVariants && id === 'WorkingPaperType' ?
        options.map(option => option.replace('Kertas Kerja', 'Kertas  Kerja')) : loaded;
      for (const option of source.filter(s => s.includes(query))) {
        const element = document.createElement('li');
        element.setAttribute('role', 'option');
        if (window.dropdownAccessibleNamesDiffer &&
            (id === 'WorkingPaperType' || option === 'SPT Masa  PPh Pasal 21/26' ||
                option === 'SPT Pajak Penghasilan Badan Dolar'))
          element.setAttribute('aria-label', 'Synthetic option label');
        element.textContent = option;
        element.addEventListener('click', () => {
          closePanel(panel);
          if (id === 'WorkingPaperType' && window.ignoreFirstWorksheetSelection &&
              ++window.worksheetSelectionAttempts === 1) return;
          const commitLabel = () => {
            box.querySelector('.p-dropdown-label').textContent = option;
            if (id === 'WorkingPaperType' && window.deferObjectOptions)
              window.objectsReadyAt = Date.now() + 1000;
          };
          if (id === 'TaxReturnType' && window.catalogCaptionVariants) setTimeout(commitLabel, 350);
          else commitLabel();
        });
        listbox.append(element);
      }
    }
    const filter = panel.querySelector('input');
    if (id === 'WorkingPaperType')
      window.redrawWorksheetOptions = () => show(filter?.value ?? '');
    filter?.addEventListener('input', event => {
      if (id === 'WorkingPaperType') window.worksheetFilters++;
      if (id === 'TaxReturnType') window.taxFilters++;
      show(event.target.value);
    });
    panel.append(listbox);
    if (id === 'WorkingPaperType' && window.deferWorksheetOptions)
      setTimeout(() => show(filter.value), 750);
    else show('');
    box.append(panel);
  });
  return box;
}
open.addEventListener('click', () => {
  window.formOpens++;
  history.pushState(null, '', window.formOverride ?? formUrl);
  open.hidden = list.hidden = true;
  creation.hidden = false;
  creation.innerHTML = '<form><input id="TaxPayerName" value="Synthetic taxpayer" disabled>' +
    '<input id="TaxPayerTIN" value="0000000000000000" disabled><textarea id="Comments"></textarea></form>' +
    '<button type="submit" id="createWorkingPaper">Membuat</button><button type="submit">Batal</button>';
  const form = creation.querySelector('form');
  if (window.identityMode === 'blank') form.querySelector('#TaxPayerTIN').value = ' ';
  if (window.identityMode === 'editable') form.querySelector('#TaxPayerTIN').disabled = false;
  if (window.delayedIdentity) {
    const name = form.querySelector('#TaxPayerName');
    const tin = form.querySelector('#TaxPayerTIN');
    name.value = tin.value = '';
    setTimeout(() => { name.value = 'Synthetic taxpayer'; }, 450);
    setTimeout(() => { tin.value = '0000000000000000'; }, 900);
  }
  for (const [id, options] of Object.entries(values)) form.append(dropdown(id, options));
  const [create, cancel] = creation.querySelectorAll('button');
  cancel.addEventListener('click', closeForm);
  create.addEventListener('click', () => {
    window.clicks++;
    const picked = Object.keys(values).map(id => form.querySelector('#' + id + ' span').textContent);
    const [tax, period, kind, object, owner] = picked;
    rows.push(['', window.wrongProcess ? 'Pengawasan' : 'Pemeriksaan',
        owner, tax, period, kind, window.uncertain ? 'Tidak cocok' : object]);
    if (!window.optimistic) localStorage.setItem('kkp-test-rows', JSON.stringify(rows));
    renderRows();
    closeForm();
  });
});
</script>
'''
_PAGES = '''
<script>
const controls = document.createElement('div');
controls.innerHTML = '<button class="p-paginator-first">First</button>' +
                     '<button class="p-paginator-next">Next</button>';
list.append(controls);
let scans = 0;
function showPage(index) {
  const tbody = list.querySelector('tbody');
  tbody.replaceChildren();
  const row = tbody.insertRow();
  row.id = 'synthetic-' + index;
  const period = index === 1 ? 'Januari 2025' :
     (window.drift && scans > 0 ? 'Maret 2025' : 'Februari 2025');
  for (const value of ['', 'Pemeriksaan', 'Audit', 'SPT Masa PPN', period, 'Worksheet', 'Object'])
    row.insertCell().textContent = value;
  list.querySelector('.p-paginator-current').textContent = 'Menampilkan ' + index +
    ' sampai ' + index + ' dari 2 entri';
}
controls.querySelector('.p-paginator-first').onclick = () => { scans++; showPage(1); };
controls.querySelector('.p-paginator-next').onclick = () => showPage(2);
// An initial zero-row placeholder must not be accepted as the settled list.
setTimeout(() => showPage(1), 250);
</script>
'''


@pytest.mark.parametrize('mode', [
    'verified', 'uncertain', 'declined', 'tampered', 'grid_drift', 'form_drift',
    'covered_button', 'optimistic_only', 'wrong_process',
])
def test_confirmed_kkp_clicks_only_the_batch_and_stops_on_unmatched_row(context, mode):
    page = context.new_page()
    context.route('**/*', lambda route: route.fulfill(content_type='text/html', body=(
        _HOST.format(frame=_FRAME) if route.request.url == _CASE else
        ('<script>Object.assign(window, ' + json.dumps({
            'uncertain': mode == 'uncertain', 'optimistic': mode == 'optimistic_only',
            'wrongProcess': mode == 'wrong_process',
        }) + ')</script>' + _COMPONENT)
    )) if route.request.url in (_CASE, _FRAME) else route.abort())
    job = parse_input({'url': _CASE, 'start': '2025-01', 'end': '2025-02', 'taxes': ['ppn']})
    portal = WorkingPaperPage(page, job.url, lambda: None)
    verification = context.new_page()
    # Keep the interactive page active in the synthetic browser. Opening
    # the verification tab otherwise throttles animation frames and makes
    # Playwright's real actionability checks wait seconds per click.
    # The verifier remains a separate page with an independent read.
    page.bring_to_front()
    counts = []
    confirm_packets = []

    def reply(payload):
        if payload['step'] != 'confirm':
            if payload['step'] == 'tax_objects':
                return {'options': payload['options'][:1]}
            return {'option': payload['options'][0]}
        assert portal.frame.evaluate('window.clicks') == 0
        confirm_packets.append(payload)
        return {'confirm': mode != 'declined' and (mode != 'grid_drift' or len(confirm_packets) == 1),
                'digest': 'wrong' if mode == 'tampered' else preview_digest(payload)}

    def read_latest():
        if mode == 'grid_drift' and confirm_packets:
            portal.frame.evaluate("""() => localStorage.setItem('kkp-test-rows', JSON.stringify([
                ['', 'Pemeriksaan', 'Audit', 'SPT Masa PPN', 'Januari 2025',
                 'Kertas Kerja Pajak Pertambahan Nilai', 'Objek satu']
            ]))""")
        snapshot = WorkingPaperPage(verification, job.url, lambda: None,
                                    expected_frame=portal.frame_url).snapshot()
        if mode == 'form_drift' and portal.form.is_visible():
            portal.frame.locator('#TaxObjectType span').evaluate("label => label.textContent = 'Changed'")
        if mode == 'covered_button' and portal.form.is_visible():
            portal.frame.evaluate("""() => {
                const cover = document.createElement('div');
                cover.style.cssText = 'position:fixed;inset:0;z-index:100;pointer-events:auto';
                document.body.append(cover);
            }""")
        return snapshot

    def run(reply_handler):
        return run_confirmed_batch(portal, job, reply_handler, lambda: None,
                                   lambda count, _total: counts.append(count), read_latest)

    if mode == 'verified':
        run(reply)
        assert counts == [1, 2]
        assert portal.frame.evaluate('window.clicks') == 2
        assert portal.frame.evaluate('window.formOpens') == 3

        def confirm_existing(payload):
            if payload['step'] == 'confirm':
                assert all(row['exists'] for row in payload['rows'])
                return {'confirm': True, 'digest': preview_digest(payload)}
            return {'options': payload['options'][:1]} if payload['step'] == 'tax_objects' else {
                'option': payload['options'][0]}

        run(confirm_existing)
        assert portal.frame.evaluate('window.clicks') == 2
    else:
        reasons = {'uncertain': 'result', 'declined': 'consent', 'tampered': 'consent',
                   'grid_drift': 'consent', 'form_drift': 'form_changed',
                   'covered_button': 'form_changed', 'optimistic_only': 'result',
                   'wrong_process': 'grid_process'}
        with pytest.raises(KkpRefused, match=reasons[mode]):
            run(reply)
        assert counts == []
        assert portal.frame.evaluate('window.clicks') == (
            1 if mode in ('uncertain', 'optimistic_only', 'wrong_process') else 0)
        assert portal.dispatch_attempted == (mode in ('uncertain', 'optimistic_only', 'wrong_process'))
    assert len(confirm_packets) == (2 if mode == 'grid_drift' else 1)
    if mode == 'grid_drift':
        assert [row['exists'] for row in confirm_packets[1]['rows']] == [True, False]
    assert [row['period'] for row in confirm_packets[0]['rows']] == ['Januari 2025', 'Februari 2025']


def test_even_reviewed_frame_type_is_refused_when_it_points_to_another_case(context):
    page = context.new_page()
    wrong_frame = _FRAME.replace('aaaaaaaa', 'bbbbbbbb', 1)
    context.route('**/*', lambda route: route.fulfill(content_type='text/html', body=(
        _HOST.format(frame=wrong_frame) if route.request.url == _CASE else _COMPONENT
    )) if route.request.url in (_CASE, wrong_frame) else route.abort())
    with pytest.raises(KkpRefused, match='case_binding'):
        WorkingPaperPage(page, _CASE, lambda: None)


def test_annual_kkp_preview_waits_for_both_exiting_worksheet_panels(context):
    page = context.new_page()
    context.route('**/*', lambda route: route.fulfill(content_type='text/html', body=(
        _HOST.format(frame=_FRAME) if route.request.url == _CASE else
        '<script>window.worksheetExitAnimation = true</script>' + _COMPONENT
    )) if route.request.url in (_CASE, _FRAME) else route.abort())
    job = parse_input({'url': _CASE, 'start': '2025-01', 'end': '2025-12', 'taxes': ['rupiah']})
    portal = WorkingPaperPage(page, _CASE, lambda: None)
    previews = []

    def reply(packet):
        if packet['step'] == 'confirm':
            previews.append(packet['rows'])
            return {'confirm': False, 'digest': preview_digest(packet)}
        return {'option': packet['options'][0]}

    with pytest.raises(KkpRefused, match='consent'):
        run_confirmed_batch(portal, job, reply, lambda: None,
                            lambda *_: pytest.fail('verified a write during preview'),
                            portal.snapshot)
    assert previews == [[{
        'tax': 'SPT PPh Badan Rupiah', 'period': 'Januari - Desember 2025',
        'worksheet': 'Kertas Kerja Pajak Pertambahan Nilai', 'tax_object': 'Objek satu', 'exists': False,
    }]]
    assert portal.frame.evaluate('window.panelsAtObjectOpen') == [0, 0]
    assert portal.frame.evaluate('window.clicks') == 0


@pytest.mark.parametrize('different_accessible_name', [False, True])
def test_kkp_previews_pph21_by_rendered_caption(context, monkeypatch, different_accessible_name):
    page = context.new_page()
    setup = ('<script>window.pph21TaxCaption = true; window.dropdownAccessibleNamesDiffer = '
             + json.dumps(different_accessible_name) + '</script>')
    context.route('**/*', lambda route: route.fulfill(content_type='text/html', body=(
        _HOST.format(frame=_FRAME) if route.request.url == _CASE else setup + _COMPONENT
    )) if route.request.url in (_CASE, _FRAME) else route.abort())
    portal = WorkingPaperPage(page, _CASE, lambda: None)
    caption = 'SPT Masa PPh Pasal 21/26'
    job = parse_input({'url': _CASE, 'start': '2025-01', 'end': '2025-01', 'taxes': ['pph21'],
                       'choices': {'pph21': {'worksheet': 'Jenis lain', 'tax_objects': ['Objek dua']}}})
    previews = []
    tax_diagnostics = []

    def record(event, **fields):
        if event == 'kkp.dropdown' and fields['kkp_dropdown'] == 'TaxReturnType':
            tax_diagnostics.append(fields)

    monkeypatch.setattr(kkp_browser.diagnostics, 'record', record)

    def reply(packet):
        assert packet['step'] == 'confirm'
        previews.append(packet['rows'])
        assert portal.dropdown('TaxReturnType').locator('.p-dropdown-label').inner_text() == 'SPT Masa  PPh Pasal 21/26'
        assert portal.dropdown('WorkingPaperType').locator('.p-dropdown-label').inner_text() == 'Jenis lain'
        return {'confirm': False, 'digest': preview_digest(packet)}

    with pytest.raises(KkpRefused, match='consent'):
        run_confirmed_batch(portal, job, reply, lambda: None,
                            lambda *_: pytest.fail('verified a write during preview'),
                            portal.snapshot)
    assert previews == [[{
        'tax': caption, 'period': 'Januari 2025', 'worksheet': 'Jenis lain',
        'tax_object': 'Objek dua', 'exists': False,
    }]]
    assert tax_diagnostics == [{
        'operation': 'kkp', 'kkp_dropdown': 'TaxReturnType', 'kkp_requested_label': caption,
        'kkp_visible_options': ['SPT Masa PPN', caption],
        'kkp_displayed_label': 'SPT Masa  PPh Pasal 21/26',
    }]
    assert portal.frame.evaluate('window.taxFilters') == 0
    assert portal.frame.evaluate('window.worksheetFilters') == 0
    assert portal.frame.evaluate('window.clicks') == 0
    portal.cancel_form()


def test_kkp_refuses_two_visible_pph21_options_with_the_same_caption(context):
    page = context.new_page()
    context.route('**/*', lambda route: route.fulfill(content_type='text/html', body=(
        _HOST.format(frame=_FRAME) if route.request.url == _CASE else
        '<script>window.pph21TaxCaption = window.pph21Duplicate = true</script>' + _COMPONENT
    )) if route.request.url in (_CASE, _FRAME) else route.abort())
    portal = WorkingPaperPage(page, _CASE, lambda: None)
    job = parse_input({'url': _CASE, 'start': '2025-01', 'end': '2025-01', 'taxes': ['pph21'],
                       'choices': {'pph21': {'worksheet': 'Jenis lain', 'tax_objects': ['Objek dua']}}})

    with pytest.raises(KkpRefused, match='dropdown_option_ambiguous'):
        run_confirmed_batch(portal, job, lambda _: pytest.fail('previewed an ambiguous option'), lambda: None,
                            lambda *_: pytest.fail('verified a write during an ambiguous selection'),
                            portal.snapshot)
    assert portal.frame.evaluate('window.taxFilters') == 0
    assert portal.frame.evaluate('window.clicks') == 0


@pytest.mark.parametrize('drift_at_dispatch', [False, True])
def test_kkp_rechecks_a_short_first_verifier_grid_without_dispatching(
        context, monkeypatch, drift_at_dispatch):
    page = context.new_page()
    verifier_page = context.new_page()
    existing = [['', 'Pemeriksaan', 'Audit', 'SPT Masa PPh Pasal 21/26',
                 'Januari 2025', 'Jenis lain', 'Objek dua']]
    stored = ('<script>localStorage.setItem("kkp-test-rows", '
              + json.dumps(json.dumps(existing)) + ')</script>')
    verifier_reads = []

    def route_case(route):
        if route.request.url == _CASE:
            route.fulfill(content_type='text/html', body=_HOST.format(frame=_FRAME))
        elif route.request.url == _FRAME:
            short = json.dumps(len(verifier_reads) == 2
                               or (len(verifier_reads) == 5 and drift_at_dispatch))
            route.fulfill(content_type='text/html', body=stored + (
                '<script>window.pph21TaxCaption = true; window.shortVerifier = ' + short + '</script>'
            ) + _COMPONENT)
        else:
            route.abort()

    context.route('**/*', route_case)
    job = parse_input({'url': _CASE, 'start': '2025-01', 'end': '2025-02', 'taxes': ['pph21'],
                       'choices': {'pph21': {'worksheet': 'Jenis lain', 'tax_objects': ['Objek dua']}}})
    portal = WorkingPaperPage(page, _CASE, lambda: None)

    def read_latest():
        verifier_reads.append(None)
        snapshot = WorkingPaperPage(verifier_page, _CASE, lambda: None,
                                    expected_frame=portal.frame_url).snapshot()
        verifier_reads[-1] = snapshot.total()
        return snapshot

    def prevent_dispatch(*args, **kwargs):
        assert not drift_at_dispatch
        raise KkpRefused('before_dispatch')

    def reply(packet):
        assert packet['step'] == 'confirm'
        assert [item['exists'] for item in packet['rows']] == [True, False]
        monkeypatch.setattr(portal.form, 'evaluate', prevent_dispatch)
        return {'confirm': True, 'digest': preview_digest(packet)}

    processed = []
    with pytest.raises(KkpRefused, match='inventory_changed' if drift_at_dispatch else 'before_dispatch'):
        run_confirmed_batch(portal, job, reply, lambda: None,
                            lambda count, _total: processed.append(count), read_latest)
    assert verifier_reads == [1, 0, 1, 1, 0 if drift_at_dispatch else 1]
    assert processed == [1]
    assert portal.frame.evaluate('window.clicks') == 0


@pytest.mark.parametrize('converges', [True, False])
def test_kkp_same_count_verifier_drift_requires_fresh_agreement_and_consent(context, monkeypatch, converges):
    page = context.new_page()
    verifier_page = context.new_page()
    first = [['', 'Pemeriksaan', 'Audit', 'SPT PPh Badan Rupiah', 'Januari - Desember 2025',
              'Jenis lain', 'Objek dua']]
    latest = [['', 'Pemeriksaan', 'Audit', 'SPT Masa PPh Pasal 21/26', 'Januari 2025',
               'Jenis lain', 'Objek dua']]
    verifier_reads = 0
    reading_verifier = False

    def route_case(route):
        if route.request.url == _CASE:
            route.fulfill(content_type='text/html', body=_HOST.format(frame=_FRAME))
        elif route.request.url == _FRAME:
            rows = latest if verifier_reads >= 2 and (reading_verifier or converges) else first
            setup = ('<script>window.pph21TaxCaption = true; window.verificationFixtureRows = '
                     + json.dumps(rows) + '</script>')
            route.fulfill(content_type='text/html', body=setup + _COMPONENT)
        else:
            route.abort()

    context.route('**/*', route_case)
    job = parse_input({'url': _CASE, 'start': '2025-01', 'end': '2025-02', 'taxes': ['pph21'],
                       'choices': {'pph21': {'worksheet': 'Jenis lain', 'tax_objects': ['Objek dua']}}})
    portal = WorkingPaperPage(page, _CASE, lambda: None)
    previews = []
    detached_options = []
    capture_labels = portal._visible_option_labels

    def redraw_after_read(options, labels):
        capture_labels(options, labels)
        if (verifier_reads == 3 and not detached_options
                and portal.dropdown('WorkingPaperType').locator('.p-dropdown-panel').is_visible()):
            detached_options.append(True)
            portal.frame.evaluate('window.redrawWorksheetOptions()')

    monkeypatch.setattr(portal, '_visible_option_labels', redraw_after_read)

    def read_latest():
        nonlocal verifier_reads, reading_verifier
        verifier_reads += 1
        reading_verifier = True
        try:
            return WorkingPaperPage(verifier_page, _CASE, lambda: None,
                                    expected_frame=portal.frame_url).snapshot()
        finally:
            reading_verifier = False

    def reply(packet):
        assert packet['step'] == 'confirm'
        previews.append([item['exists'] for item in packet['rows']])
        assert portal.frame.evaluate('window.clicks') == 0
        return {'confirm': len(previews) == 1, 'digest': preview_digest(packet)}

    with pytest.raises(KkpRefused, match='consent' if converges else 'inventory_changed') as refused:
        run_confirmed_batch(portal, job, reply, lambda: None,
                            lambda *_: pytest.fail('processed a row without fresh consent'), read_latest)
    assert previews == ([[False, False], [True, False]] if converges else [[False, False]])
    assert verifier_reads == 3
    assert detached_options == ([True] if converges else [])
    if not converges:
        assert refused.value.inventory_stage == 'verification_refresh'
    assert portal.frame.evaluate('window.clicks') == 0


def test_kkp_preview_recovers_existing_january_and_fills_february_and_march_without_dispatch(context, monkeypatch):
    page = context.new_page()
    worksheet = 'Kertas Kerja Pemotongan Pajak'
    tax_object = 'Pajak Penghasilan Pasal 21'
    january = ['', 'Pemeriksaan', 'Audit', 'SPT Masa PPh Pasal 21/26', 'Januari 2025', worksheet, tax_object]
    badan = ['', 'Pemeriksaan', 'Audit', 'SPT PPh Badan Rupiah', 'Januari - Desember 2025',
             'Synthetic worksheet', 'Synthetic tax object']
    verifier = None
    read_count = 0

    def route_case(route):
        if route.request.url == _CASE:
            route.fulfill(content_type='text/html', body=_HOST.format(frame=_FRAME))
        elif route.request.url == _FRAME:
            rows = [badan, january] if read_count else [badan]
            setup = ('<script>window.pph21TaxCaption = window.pph21WorksheetFixture = true; '
                     'window.verificationFixtureRows = ' + json.dumps(rows) + '</script>')
            route.fulfill(content_type='text/html', body=setup + _COMPONENT)
        else:
            route.abort()

    context.route('**/*', route_case)
    job = parse_input({'url': _CASE, 'start': '2025-01', 'end': '2025-03', 'taxes': ['pph21'],
                       'choices': {'pph21': {'worksheet': worksheet, 'tax_objects': [tax_object]}}})
    portal = WorkingPaperPage(page, _CASE, lambda: None)
    processed = []

    def read_latest():
        nonlocal verifier, read_count
        read_count += 1
        if verifier is None:
            assert not portal.form.is_visible()
            verifier = portal.open_verifier_tab()
        return WorkingPaperPage(verifier, _CASE, lambda: None,
                                expected_frame=portal.frame_url).snapshot()

    def reply(packet):
        assert packet['step'] == 'confirm'
        assert [row['exists'] for row in packet['rows']] == [True, False, False]
        assert portal.dropdown('TaxPeriod').locator('.p-dropdown-label').inner_text() == 'Februari 2025'
        evaluate = portal.form.evaluate

        def read_or_prevent_dispatch(script, *args, **kwargs):
            if 'button.click()' in script:
                assert portal.dropdown('TaxPeriod').locator('.p-dropdown-label').inner_text() == 'Februari 2025'
                assert read_count >= 5
                raise KkpRefused('before_dispatch')
            return evaluate(script, *args, **kwargs)

        monkeypatch.setattr(portal.form, 'evaluate', read_or_prevent_dispatch)
        return {'confirm': True, 'digest': preview_digest(packet)}

    with pytest.raises(KkpRefused, match='before_dispatch'):
        run_confirmed_batch(portal, job, reply, lambda: None, lambda done, _total: processed.append(done), read_latest)
    assert processed == [1]
    portal.cancel_form()
    portal._open_filled_form(kkp_browser.KkpRow('SPT Masa PPh Pasal 21/26', 'Maret 2025', worksheet, tax_object))
    assert portal.dropdown('WorkingPaperType').locator('.p-dropdown-label').inner_text() == worksheet
    assert portal.dropdown('TaxPeriod').locator('.p-dropdown-label').inner_text() == 'Maret 2025'
    assert portal.frame.evaluate('window.clicks') == 0
    assert verifier is not None
    assert WorkingPaperPage(verifier, _CASE, lambda: None).snapshot().total() == 2


@pytest.mark.parametrize('verified', [True, False])
def test_kkp_records_both_row_intervals_only_after_their_boundaries(context, monkeypatch, tmp_path, verified):
    page = context.new_page()
    context.route('**/*', lambda route: route.fulfill(content_type='text/html', body=(
        _HOST.format(frame=_FRAME) if route.request.url == _CASE else _COMPONENT
    )) if route.request.url in (_CASE, _FRAME) else route.abort())
    job = parse_input({'url': _CASE, 'start': '2025-01', 'end': '2025-01', 'taxes': ['ppn'],
                       'choices': {'ppn': {'worksheet': 'Jenis lain', 'tax_objects': ['Objek dua']}}})
    portal = WorkingPaperPage(page, _CASE, lambda: None)
    progress = []

    def confirm(packet):
        assert packet['step'] == 'confirm'

        def synthetic_dispatch_timestamp(script, *_args, **_kwargs):
            assert 'button.click()' in script
            assert portal.frame.evaluate('window.clicks') == 0
            return int(time.time() * 1000)

        monkeypatch.setattr(portal.form, 'evaluate', synthetic_dispatch_timestamp)
        return {'confirm': True, 'digest': preview_digest(packet)}

    grid_row = kkp_browser.GridRow(
        '', ('', 'Pemeriksaan', 'Audit', 'SPT Masa PPN', 'Januari 2025', 'Jenis lain', 'Objek dua'))
    final_grid = Counter({grid_row: 1}) if verified else Counter()
    monkeypatch.setattr(portal, '_observe_created_result', lambda _baseline, _reader: final_grid)

    def run():
        run_confirmed_batch(portal, job, confirm, lambda: None, lambda count, _: progress.append(count), Counter)

    with kkp_browser.diagnostics.session(tmp_path, 'worker') as log:
        if verified:
            run()
        else:
            with pytest.raises(KkpRefused, match='^result$'):
                run()
        assert log.flush()

    events = [json.loads(line) for path in (tmp_path / 'logs').glob('diag-*.jsonl')
              for line in path.read_text(encoding='utf-8').splitlines()]
    timings = [event for event in events if event['event'] == 'kkp.row_timing']
    assert [event['kkp_row_timing_step'] for event in timings] == (
        ['audit_to_click', 'click_to_verified'] if verified else ['audit_to_click'])
    assert all(event['ordinal'] == 1 and event['duration_ms'] >= 0 for event in timings)
    assert progress == ([1] if verified else [])
    assert portal.frame.evaluate('window.clicks') == 0


def test_kkp_retries_a_timed_out_read_only_grid_sample(context, monkeypatch):
    page = context.new_page()
    context.route('**/*', lambda route: route.fulfill(content_type='text/html', body=(
        _HOST.format(frame=_FRAME) if route.request.url == _CASE else _COMPONENT
    )) if route.request.url in (_CASE, _FRAME) else route.abort())
    portal = WorkingPaperPage(page, _CASE, lambda: None)
    evaluate = portal.table.evaluate
    expired = False

    def sample(*args, **kwargs):
        nonlocal expired
        if not expired:
            expired = True
            raise kkp_browser.BrowserTimeout('Synthetic read timeout')
        return evaluate(*args, **kwargs)

    monkeypatch.setattr(portal.table, 'evaluate', sample)
    assert not portal.snapshot()
    assert expired and portal.frame.evaluate('window.clicks') == 0


def _ppn_grid_row(period):
    return kkp_browser.GridRow('', ('', 'Pemeriksaan', 'Audit', 'SPT Masa PPN', period, 'Jenis lain', 'Objek dua'))


@pytest.mark.parametrize('settles', [True, False])
def test_kkp_result_waits_through_a_transient_empty_primary_list(context, monkeypatch, settles):
    # Live Coretax rendered "0 entri" twice right after Membuat on a six-row
    # list. That sample must not be compared with the verifier as a result.
    page = context.new_page()
    visits = 0

    def route_case(route):
        nonlocal visits
        if route.request.url == _CASE:
            visits += 1
            route.fulfill(content_type='text/html', body=_HOST.format(frame=_FRAME))
        elif route.request.url == _FRAME:
            route.fulfill(content_type='text/html', body=_COMPONENT)
        else:
            route.abort()

    context.route('**/*', route_case)
    monkeypatch.setattr(kkp_browser, '_RESULT_TRANSIENT_SECONDS', 0.3)
    monkeypatch.setattr(kkp_browser, '_RESULT_SECONDS', 2)
    portal = WorkingPaperPage(page, _CASE, lambda: None)
    baseline = Counter([_ppn_grid_row('Januari 2025'), _ppn_grid_row('Februari 2025')])
    created = baseline + Counter([_ppn_grid_row('Maret 2025')])
    samples = [Counter(), Counter([_ppn_grid_row('Januari 2025')])]
    verifier_reads = []
    events = []

    def primary_snapshot():
        if samples:
            return samples.pop(0)
        return created if settles else Counter()

    def read_latest():
        verifier_reads.append(None)
        return created

    monkeypatch.setattr(portal, 'snapshot', primary_snapshot)
    monkeypatch.setattr(kkp_browser.diagnostics, 'record', lambda event, **fields: events.append((event, fields)))
    if settles:
        observed = portal._observe_created_result(baseline, read_latest)
        assert observed == created
        verify_created(baseline, observed, kkp_browser.KkpRow('SPT Masa PPN', 'Maret 2025', 'Jenis lain', 'Objek dua'))
        assert len(verifier_reads) == 1
        assert visits == 1
    else:
        with pytest.raises(KkpRefused, match='^result$'):
            portal._observe_created_result(baseline, read_latest)
        assert verifier_reads == []
        assert visits == 2
    transient = [fields for event, fields in events
                 if event == 'kkp.inventory_difference' and fields['kkp_inventory_stage'] == 'result_transient']
    assert len(transient) == 1
    assert [event for event, _ in events].count('kkp.result_read_refresh') == (0 if settles else 1)
    assert portal.frame.evaluate('window.clicks') == 0
    assert portal.dispatch_attempted is False


@pytest.mark.parametrize(('recovery', 'hidden_visits', 'recovers'), [
    ('verifier_reload', {1}, True),
    ('primary_reload', {1}, True),
    ('verifier_reload', {1, 2}, False),
])
def test_kkp_hidden_list_is_incomplete_and_reloads_the_same_case_once(
        context, monkeypatch, recovery, hidden_visits, recovers):
    # A list that never becomes visible used to escape as an unclassified
    # Playwright timeout after a dispatched row, without a read-only reload.
    page = context.new_page()
    visits = 0

    def route_case(route):
        nonlocal visits
        if route.request.url == _CASE:
            visits += 1
            route.fulfill(content_type='text/html', body=_HOST.format(frame=_FRAME))
        elif route.request.url == _FRAME:
            hide = '<script>list.hidden = true</script>' if visits in hidden_visits else ''
            route.fulfill(content_type='text/html', body=_COMPONENT + hide)
        else:
            route.abort()

    context.route('**/*', route_case)
    portal = WorkingPaperPage(page, _CASE, lambda: None)
    events = []
    monkeypatch.setattr(kkp_browser.diagnostics, 'record', lambda event, **fields: events.append((event, fields)))
    if recovers:
        assert portal.snapshot_with_reload(recovery) == Counter()
    else:
        with pytest.raises(KkpRefused, match='^grid_incomplete$'):
            portal.snapshot_with_reload(recovery)
    assert visits == 2
    assert [fields['kkp_pagination_recovery'] for event, fields in events
            if event == 'kkp.pagination_recovery'] == [recovery]
    assert [fields['kkp_grid_state'] for event, fields in events
            if event == 'kkp.grid_readiness'] == ['table_hidden'] * len(hidden_visits)
    assert portal.frame.evaluate('window.clicks') == 0


def test_kkp_reopens_a_stale_dependent_object_list_before_refusing_a_saved_choice(context, monkeypatch):
    # The saved object choice exists, but the object panel was opened before
    # Coretax loaded the list for the committed worksheet.
    page = context.new_page()
    context.route('**/*', lambda route: route.fulfill(content_type='text/html', body=(
        _HOST.format(frame=_FRAME) if route.request.url == _CASE else
        '<script>window.deferObjectOptions = true</script>' + _COMPONENT
    )) if route.request.url in (_CASE, _FRAME) else route.abort())
    events = []
    monkeypatch.setattr(kkp_browser.diagnostics, 'record', lambda event, **fields: events.append((event, fields)))
    portal = WorkingPaperPage(page, _CASE, lambda: None)
    assert [fields['kkp_load_step'] for event, fields in events if event == 'kkp.load_timing'] == [
        'navigation', 'frame', 'open_button', 'network_idle']
    assert all(fields['duration_ms'] >= 0 for event, fields in events if event == 'kkp.load_timing')
    job = parse_input({'url': _CASE, 'start': '2025-01', 'end': '2025-01', 'taxes': ['ppn'],
                       'choices': {'ppn': {'worksheet': 'Jenis lain', 'tax_objects': ['Objek dua']}}})
    previews = []

    def reply(packet):
        assert packet['step'] == 'confirm'
        assert portal.dropdown('TaxObjectType').locator('.p-dropdown-label').inner_text() == 'Objek dua'
        previews.append(packet['rows'])
        return {'confirm': False, 'digest': preview_digest(packet)}

    with pytest.raises(KkpRefused, match='consent'):
        run_confirmed_batch(portal, job, reply, lambda: None,
                            lambda *_: pytest.fail('verified a write during preview'), portal.snapshot)
    assert [row['tax_object'] for row in previews[0]] == ['Objek dua']
    assert [fields for event, fields in events
            if event == 'kkp.dropdown' and fields['kkp_dropdown'] == 'TaxObjectType'] == [{
        'operation': 'kkp', 'kkp_dropdown': 'TaxObjectType', 'kkp_requested_label': 'Objek dua',
        'kkp_visible_options': ['Objek satu', 'Objek dua'], 'kkp_displayed_label': 'Objek dua',
    }]
    assert portal.frame.evaluate('window.clicks') == 0
    portal.cancel_form()


@pytest.mark.parametrize('verifier_has_may', [True, False])
def test_kkp_reloads_incomplete_primary_result_across_page_boundary_without_writing(
        context, monkeypatch, verifier_has_may):
    page = context.new_page()
    verifier_page = context.new_page()
    worksheet = 'Kertas Kerja Pemotongan Pajak'
    tax_object = 'Pajak Penghasilan Pasal 21'
    tax = 'SPT Masa PPh Pasal 21/26'
    badan = ['', 'Pemeriksaan', 'Audit', 'SPT PPh Badan Rupiah', 'Januari - Desember 2025',
             'Synthetic worksheet', 'Synthetic tax object']
    existing = [badan] + [['', 'Pemeriksaan', 'Audit', tax, f'{month} 2025', worksheet, tax_object]
                          for month in ('Januari', 'Februari', 'Maret', 'April')]
    may = ['', 'Pemeriksaan', 'Audit', tax, 'Mei 2025', worksheet, tax_object]
    baseline = Counter(kkp_browser.GridRow('', tuple(row)) for row in existing)
    visits = 0
    rereads = []
    readiness = []
    paginate = """
    <script>
    function displayPage(first) {
      const tbody = list.querySelector('tbody');
      tbody.replaceChildren();
      const last = Math.min(first + 5, rows.length);
      for (const cells of rows.slice(first, last)) {
        const row = tbody.insertRow();
        for (const cell of cells) row.insertCell().textContent = cell;
      }
      const reportedLast = window.incompletePage ? rows.length : last;
      list.querySelector('.p-paginator-current').textContent =
        'Menampilkan ' + (first + 1) + ' sampai ' + reportedLast + ' dari ' + rows.length + ' entri';
    }
    const controls = document.createElement('div');
    controls.innerHTML = '<button class="p-paginator-first">First</button>' +
                         '<button class="p-paginator-next">Next</button>';
    list.append(controls);
    controls.querySelector('.p-paginator-first').onclick = () => displayPage(0);
    controls.querySelector('.p-paginator-next').onclick = () => displayPage(5);
    displayPage(0);
    </script>
    """

    def route_case(route):
        nonlocal visits
        if route.request.url == _CASE:
            visits += 1
            route.fulfill(content_type='text/html', body=_HOST.format(frame=_FRAME))
        elif route.request.url == _FRAME:
            rows = existing + ([may] if visits < 3 or verifier_has_may else [])
            setup = ('<script>window.verificationFixtureRows = ' + json.dumps(rows)
                     + '; window.incompletePage = ' + json.dumps(visits == 1) + '</script>')
            route.fulfill(content_type='text/html', body=setup + _COMPONENT + paginate)
        else:
            route.abort()

    context.route('**/*', route_case)
    monkeypatch.setattr(kkp_browser, '_GRID_READY_SECONDS', 1.5)
    portal = WorkingPaperPage(page, _CASE, lambda: None)

    def record(event, **fields):
        if event == 'kkp.result_read_refresh':
            rereads.append(event)
        if event == 'kkp.grid_readiness':
            readiness.append((fields['kkp_grid_state'], fields['kkp_grid_total'], fields['kkp_grid_rows']))

    monkeypatch.setattr(kkp_browser.diagnostics, 'record', record)

    def read_latest():
        return WorkingPaperPage(verifier_page, _CASE, lambda: None,
                                expected_frame=portal.frame_url).snapshot()

    if verifier_has_may:
        observed = portal._observe_created_result(baseline, read_latest)
        may_row = kkp_browser.KkpRow(tax, 'Mei 2025', worksheet, tax_object)
        june_row = kkp_browser.KkpRow(tax, 'Juni 2025', worksheet, tax_object)
        verify_created(baseline, observed, may_row)
        assert [item['exists'] for item in kkp_browser.preview_batch([may_row, june_row], observed)] == [True, False]
    else:
        with pytest.raises(KkpRefused, match='^result$'):
            portal._observe_created_result(baseline, read_latest)
    assert visits == 3
    assert rereads == ['kkp.result_read_refresh']
    assert readiness == [('body_count', 6, 5)]
    assert portal.frame.evaluate('window.clicks') == 0
    assert portal.dispatch_attempted is False


def test_unifikasi_upfront_choices_preview_all_objects_per_month_without_writing(context, monkeypatch):
    page = context.new_page()
    existing = [['', 'Pemeriksaan', 'Audit', 'SPT Masa PPh Unifikasi', 'Januari 2025',
                 _UNIFIKASI_WORKSHEET, _UNIFIKASI_OBJECTS[0]]]
    stored = ('<script>window.catalogCaptionVariants = window.deferWorksheetOptions = true;'
              'window.ignoreFirstWorksheetSelection = true;'
              'localStorage.setItem("kkp-test-rows", ' + json.dumps(json.dumps(existing)) + ')</script>')
    context.route('**/*', lambda route: route.fulfill(content_type='text/html', body=(
        _HOST.format(frame=_FRAME) if route.request.url == _CASE else stored + _UNIFIKASI_FIXTURE + _COMPONENT
    )) if route.request.url in (_CASE, _FRAME) else route.abort())
    job = parse_input({'url': _CASE, 'start': '2025-01', 'end': '2025-02', 'taxes': ['unifikasi'],
                       'choices': {'unifikasi': {'worksheet': _UNIFIKASI_WORKSHEET,
                                                 'tax_objects': _UNIFIKASI_OBJECTS}}})
    portal = WorkingPaperPage(page, _CASE, lambda: None)
    monkeypatch.setattr(portal, 'catalog', lambda _field: pytest.fail('Rescanned saved catalog choices'))
    previews = []

    def reply(packet):
        assert packet['step'] == 'confirm'
        assert portal.form.is_visible()
        assert portal.frame.evaluate('window.formOpens') == 1
        assert portal.dropdown('TaxObjectType').locator('.p-dropdown-label').inner_text() == _UNIFIKASI_OBJECTS[1]
        previews.append(packet['rows'])
        return {'confirm': False, 'digest': preview_digest(packet)}

    with pytest.raises(KkpRefused, match='consent'):
        run_confirmed_batch(portal, job, reply, lambda: None,
                            lambda *_: pytest.fail('verified a write during preview'), portal.snapshot)
    assert len(previews) == 1
    assert [(row['period'], row['tax_object']) for row in previews[0]] == [
        (period, obj) for period in ('Januari 2025', 'Februari 2025') for obj in _UNIFIKASI_OBJECTS
    ]
    assert [row['exists'] for row in previews[0]] == [True, False, False, False, False, False]
    assert portal.frame.evaluate('window.worksheetFilters') == 0
    assert portal.frame.evaluate('window.worksheetSelectionAttempts') == 2
    assert portal.frame.evaluate('window.clicks') == 0


@pytest.mark.parametrize('fixture_option', [None, 'catalogCaptionVariants', 'ignoreFirstWorksheetSelection'])
def test_kkp_refresh_reads_live_unifikasi_pairs_without_preview_or_submission(context, fixture_option):
    page = context.new_page()
    context.route('**/*', lambda route: route.fulfill(content_type='text/html', body=(
        _HOST.format(frame=_FRAME) if route.request.url == _CASE else
        '<script>Object.assign(window, ' + json.dumps({fixture_option: True} if fixture_option else {}) +
        ')</script>' +
        _UNIFIKASI_FIXTURE + _COMPONENT
    )) if route.request.url in (_CASE, _FRAME) else route.abort())
    job = parse_input({'url': _CASE, 'start': '2025-01', 'end': '2025-02',
                       'taxes': ['unifikasi'], 'catalog_refresh': True})
    portal = WorkingPaperPage(page, _CASE, lambda: None)
    assert portal.read_catalog(job) == {'unifikasi': {_UNIFIKASI_WORKSHEET: _UNIFIKASI_OBJECTS}}
    if fixture_option == 'ignoreFirstWorksheetSelection':
        assert portal.frame.evaluate('window.worksheetSelectionAttempts') == 2
    assert portal.frame.evaluate('window.clicks') == 0
    assert not portal.form.is_visible()


def test_kkp_refresh_reads_badan_rupiah_and_dolar_by_rendered_captions(context):
    page = context.new_page()
    setup = ('<script>window.mixedCatalogTypes = window.catalogDolarFixture = '
             'window.dropdownAccessibleNamesDiffer = true</script>')
    context.route('**/*', lambda route: route.fulfill(content_type='text/html', body=(
        _HOST.format(frame=_FRAME) if route.request.url == _CASE else setup + _COMPONENT
    )) if route.request.url in (_CASE, _FRAME) else route.abort())
    job = parse_input({'url': _CASE, 'start': '2025-01', 'end': '2025-12',
                       'taxes': ['rupiah', 'dolar'], 'catalog_refresh': True})
    portal = WorkingPaperPage(page, _CASE, lambda: None)

    expected = {'Kertas Kerja Pajak Pertambahan Nilai': ['Objek satu', 'Objek dua'],
                'Jenis lain': ['Objek satu', 'Objek dua']}
    assert portal.read_catalog(job) == {'rupiah': expected, 'dolar': expected}
    assert portal.frame.evaluate('window.formOpens') == 2
    assert portal.frame.evaluate('window.taxFilters') == 0
    assert portal.frame.evaluate('window.worksheetFilters') == 0
    assert portal.frame.evaluate('window.clicks') == 0
    assert not portal.form.is_visible()


def test_kkp_previews_bundled_choice_with_live_choices_for_uncatalogued_tax(context):
    page = context.new_page()
    context.route('**/*', lambda route: route.fulfill(content_type='text/html', body=(
        _HOST.format(frame=_FRAME) if route.request.url == _CASE else
        '<script>window.mixedCatalogTypes = true</script>' + _COMPONENT
    )) if route.request.url in (_CASE, _FRAME) else route.abort())
    portal = WorkingPaperPage(page, _CASE, lambda: None)
    job = parse_input({
        'url': _CASE, 'start': '2025-01', 'end': '2025-01', 'taxes': ['rupiah', 'ppn'],
        'choices': {'rupiah': {'worksheet': 'Jenis lain', 'tax_objects': ['Objek dua']}},
    })
    packets = []

    def reply(packet):
        packets.append(packet)
        if packet['step'] == 'confirm':
            return {'confirm': False, 'digest': preview_digest(packet)}
        assert packet['tax'] == 'SPT Masa PPN'
        if packet['step'] == 'tax_objects':
            return {'options': packet['options']}
        return {'option': packet['options'][0]}

    with pytest.raises(KkpRefused, match='consent'):
        run_confirmed_batch(portal, job, reply, lambda: None,
                            lambda *_: pytest.fail('verified a write during preview'), portal.snapshot)
    assert [packet['step'] for packet in packets] == ['worksheet', 'tax_objects', 'confirm']
    assert [(row['tax'], row['period'], row['worksheet'], row['tax_object']) for row in packets[-1]['rows']] == [
        ('SPT PPh Badan Rupiah', 'Januari 2025', 'Jenis lain', 'Objek dua'),
        ('SPT Masa PPN', 'Januari 2025', 'Kertas Kerja Pajak Pertambahan Nilai', 'Objek satu'),
        ('SPT Masa PPN', 'Januari 2025', 'Kertas Kerja Pajak Pertambahan Nilai', 'Objek dua'),
    ]
    assert portal.frame.evaluate('window.clicks') == 0


@pytest.mark.parametrize(('worksheet', 'objects'), [
    ('Worksheet disappeared', [_UNIFIKASI_OBJECTS[0]]),
    (_UNIFIKASI_WORKSHEET, ['Object disappeared']),
])
def test_stale_upfront_catalog_choice_is_blocked_before_preview(context, worksheet, objects):
    page = context.new_page()
    context.route('**/*', lambda route: route.fulfill(content_type='text/html', body=(
        _HOST.format(frame=_FRAME) if route.request.url == _CASE else _UNIFIKASI_FIXTURE + _COMPONENT
    )) if route.request.url in (_CASE, _FRAME) else route.abort())
    job = parse_input({'url': _CASE, 'start': '2025-01', 'end': '2025-01', 'taxes': ['unifikasi'],
                       'choices': {'unifikasi': {'worksheet': worksheet, 'tax_objects': objects}}})
    portal = WorkingPaperPage(page, _CASE, lambda: None)

    with pytest.raises(KkpRefused, match='catalog_stale'):
        run_confirmed_batch(portal, job, lambda *_: pytest.fail('Stale choices reached preview'),
                            lambda: None, lambda *_: pytest.fail('Stale choices completed a row'), portal.snapshot)
    assert portal.frame.evaluate('window.clicks') == 0


@pytest.mark.parametrize(('page_changes', 'refusal'), [
    ("open.hidden = true; setTimeout(() => { open.hidden = false; }, 450);", None),
    ("open.type = 'button';", None),
    ("open.type = 'button'; open.id = 'renderedCreateAction';", None),
    ("open.type = 'button'; open.setAttribute('aria-label', 'Create');", None),
    ("open.remove();", 'open_button_missing'),
    ("open.remove(); list.hidden = true;", 'open_button_grid_missing'),
    ("open.textContent = 'Other action';", 'open_button_signature'),
    ("open.id = 'otherAction';", 'open_button_signature'),
    ("open.type = 'button'; open.id = 'otherAction'; list.hidden = true;", 'open_button_signature'),
    ("open.type = 'button'; open.id = 'otherAction'; "
     "const wrapper = document.createElement('form'); open.before(wrapper); wrapper.append(open);",
     'open_button_signature'),
    ("open.hidden = true;", 'open_button_unavailable'),
    ("open.disabled = true;", 'open_button_unavailable'),
    ("open.after(open.cloneNode(true));", 'open_button_ambiguous'),
    ("const other = open.cloneNode(true); other.type = 'button'; other.id = 'alternate'; open.after(other);",
     'open_button_ambiguous'),
])
def test_list_waits_only_for_the_exact_owned_create_button(context, monkeypatch, page_changes, refusal):
    monkeypatch.setattr(kkp_browser, '_OPEN_BUTTON_READY_SECONDS', 1.5)
    page = context.new_page()
    context.route('**/*', lambda route: route.fulfill(content_type='text/html', body=(
        _HOST.format(frame=_FRAME) if route.request.url == _CASE else
        f'{_COMPONENT}<script>{page_changes}</script>'
    )) if route.request.url in (_CASE, _FRAME) else route.abort())
    if refusal:
        with pytest.raises(KkpRefused, match=refusal):
            WorkingPaperPage(page, _CASE, lambda: None)
    else:
        portal = WorkingPaperPage(page, _CASE, lambda: None)
        portal.open_form()
        portal.cancel_form()
        assert not portal.snapshot()
    assert page.frame(url=_FRAME).evaluate('window.clicks') == 0


@pytest.mark.parametrize('change', ['reviewed', 'case', 'component', 'query', 'path', 'list'])
def test_create_form_navigation_keeps_the_owned_case_and_component(context, change):
    form_url = {
        'reviewed': _FORM,
        'case': _FORM.replace('aaaaaaaa', 'bbbbbbbb', 1),
        'component': _FORM.replace('cccccccc', 'dddddddd', 1),
        'query': _FORM + '&unexpected=1',
        'path': _FORM.replace('/create-working-paper/', '/other/'),
        'list': _FRAME,
    }[change]
    page = context.new_page()
    context.route('**/*', lambda route: route.fulfill(content_type='text/html', body=(
        _HOST.format(frame=_FRAME) if route.request.url == _CASE else
        f'<script>window.formOverride = {json.dumps(form_url)}</script>' + _COMPONENT
    )) if route.request.url in (_CASE, _FRAME) else route.abort())
    portal = WorkingPaperPage(page, _CASE, lambda: None)
    if change == 'reviewed':
        portal.open_form()
        assert portal.frame.url == _FORM
        assert portal.frame_element.get_attribute('src') == _FRAME
        portal.cancel_form()
        assert portal.frame.url == _FRAME
        assert not portal.snapshot()
    else:
        with pytest.raises(KkpRefused, match='frame_changed'):
            portal.open_form()
    assert portal.frame.evaluate('window.clicks') == 0


def test_visible_kkp_form_waits_for_both_disabled_taxpayer_controls(context):
    page = context.new_page()
    context.route('**/*', lambda route: route.fulfill(content_type='text/html', body=(
        _HOST.format(frame=_FRAME) if route.request.url == _CASE else
        '<script>window.delayedIdentity = true</script>' + _COMPONENT
    )) if route.request.url in (_CASE, _FRAME) else route.abort())
    portal = WorkingPaperPage(page, _CASE, lambda: None)
    portal.open_form()
    assert portal.identity == ['Synthetic taxpayer', '0000000000000000']
    assert portal.frame.evaluate('window.clicks') == 0
    portal.cancel_form()
    assert not portal.snapshot()


@pytest.mark.parametrize('mode', ['blank', 'editable'])
def test_visible_kkp_form_refuses_unverified_taxpayer_after_readiness_budget(context, monkeypatch, mode):
    monkeypatch.setattr(kkp_browser, '_IDENTITY_READY_SECONDS', 0.5)
    page = context.new_page()
    context.route('**/*', lambda route: route.fulfill(content_type='text/html', body=(
        _HOST.format(frame=_FRAME) if route.request.url == _CASE else
        f'<script>window.identityMode = {json.dumps(mode)}</script>' + _COMPONENT
    )) if route.request.url in (_CASE, _FRAME) else route.abort())
    portal = WorkingPaperPage(page, _CASE, lambda: None)
    with pytest.raises(KkpRefused, match='taxpayer'):
        portal.open_form()
    assert portal.identity is None
    assert portal.frame.evaluate('window.clicks') == 0


@pytest.mark.parametrize('drift', [False, True])
def test_complete_pagination_refuses_same_total_content_changes(context, drift):
    page = context.new_page()
    context.route('**/*', lambda route: route.fulfill(content_type='text/html', body=(
        _HOST.format(frame=_FRAME) if route.request.url == _CASE else
        f'<script>window.drift = {json.dumps(drift)}</script>' + _COMPONENT + _PAGES
    )) if route.request.url in (_CASE, _FRAME) else route.abort())
    portal = WorkingPaperPage(page, _CASE, lambda: None)
    if drift:
        with pytest.raises(KkpRefused, match='grid_changed'):
            portal.snapshot()
    else:
        assert {row.identifier for row in portal.snapshot()} == {'synthetic-1', 'synthetic-2'}


@pytest.mark.parametrize('drift', [False, True])
def test_kkp_reverse_verification_reads_all_thirteen_rows_without_scrolling_back_to_first(context, drift):
    page = context.new_page()
    pager = """
    <script>
    const controls = document.createElement('div');
    controls.innerHTML = '<button class="p-paginator-first">First</button>' +
      '<button class="p-paginator-prev">Previous</button><button class="p-paginator-next">Next</button>';
    list.append(controls);
    const [firstButton, previous, next] = controls.querySelectorAll('button');
    window.turns = [];
    let offset = 0;
    function display() {
      const tbody = list.querySelector('tbody');
      tbody.replaceChildren();
      const end = Math.min(offset + 5, 13);
      for (let index = offset; index < end; index++) {
        const row = tbody.insertRow();
        row.id = 'synthetic-' + index;
        const object = window.drift && window.turns.includes('prev') && index === 5
          ? 'Changed object' : 'Synthetic object';
        for (const value of ['', 'Pemeriksaan', 'Audit', 'SPT Masa PPN', 'Januari 2025', 'Worksheet', object])
          row.insertCell().textContent = value;
      }
      list.querySelector('.p-paginator-current').textContent =
        'Menampilkan ' + (offset + 1) + ' sampai ' + end + ' dari 13 entri';
      previous.disabled = firstButton.disabled = offset === 0;
      next.disabled = end === 13;
    }
    firstButton.onclick = () => { window.turns.push('first'); offset = 0; display(); };
    previous.onclick = () => { window.turns.push('prev'); offset -= 5; display(); };
    next.onclick = () => { window.turns.push('next'); offset += 5; display(); };
    display();
    </script>
    """
    setup = '<script>window.drift = ' + json.dumps(drift) + '</script>'
    context.route('**/*', lambda route: route.fulfill(
        content_type='text/html',
        body=_HOST.format(frame=_FRAME) if route.request.url == _CASE else setup + _COMPONENT + pager,
    ) if route.request.url in (_CASE, _FRAME) else route.abort())
    portal = WorkingPaperPage(page, _CASE, lambda: None)

    if drift:
        with pytest.raises(KkpRefused, match='grid_changed'):
            portal.snapshot()
    else:
        result = portal.snapshot()
        assert result.total() == 13
        assert {row.identifier for row in result} == {f'synthetic-{index}' for index in range(13)}
    assert portal.frame.evaluate('window.turns') == ['next', 'next', 'prev', 'prev']
    assert portal.frame.evaluate('window.clicks') == 0


@pytest.mark.parametrize('mode, attempted_clicks, recoveries', [
    ('advanced', 1, ['already_advanced']),
    ('retry', 2, ['retry_next']),
    ('reload', 3, ['retry_next', 'verifier_reload']),
    ('changed', 1, []),
    ('unsettled', 4, ['retry_next', 'verifier_reload', 'retry_next']),
])
def test_kkp_verifier_recovers_next_timeout_at_the_ten_row_boundary(
        context, monkeypatch, mode, attempted_clicks, recoveries):
    page = context.new_page()
    visits = 0
    pager = """
    <script>
    const controls = document.createElement('div');
    controls.innerHTML =
      '<button class="p-paginator-prev">Previous</button><button class="p-paginator-next">Next</button>';
    list.append(controls);
    const [previous, next] = controls.querySelectorAll('button');
    function display(first) {
      const body = list.querySelector('tbody');
      body.replaceChildren();
      const end = Math.min(first + 9, 11);
      for (let index = first; index <= end; index++) {
        const row = body.insertRow();
        row.id = 'synthetic-' + index;
        for (const text of ['', 'Pemeriksaan', 'Audit', 'SPT Masa PPN', 'Januari 2025', 'Worksheet', 'Object'])
          row.insertCell().textContent = text;
      }
      list.querySelector('.p-paginator-current').textContent =
        'Menampilkan ' + first + ' sampai ' + end + ' dari 11 entri';
      previous.disabled = first === 1;
      next.disabled = end === 11;
    }
    previous.onclick = () => display(1);
    next.onclick = () => display(11);
    display(1);
    </script>
    """

    def route_case(route):
        nonlocal visits
        if route.request.url == _CASE:
            visits += 1
            route.fulfill(content_type='text/html', body=_HOST.format(frame=_FRAME))
        elif route.request.url == _FRAME:
            route.fulfill(content_type='text/html', body=_COMPONENT + pager)
        else:
            route.abort()

    context.route('**/*', route_case)
    monkeypatch.setattr(kkp_browser, '_GRID_READY_SECONDS', 1.5)
    monkeypatch.setattr(kkp_browser, '_NEXT_SETTLE_SECONDS', 0.75)
    verifier = WorkingPaperPage(page, _CASE, lambda: None, expected_frame=_FRAME)
    click = verifier._click_next
    attempts = []
    outcomes = []

    def occasionally_times_out(first, last, total):
        assert (first, last, total) == (1, 10, 11)
        attempts.append(visits)
        if mode == 'advanced':
            click(first, last, total)
        elif (mode == 'retry' and len(attempts) == 2) or (mode == 'reload' and visits == 2):
            return click(first, last, total)
        elif mode == 'changed':
            verifier.table.locator('tbody tr').first.locator('td').last.evaluate(
                "cell => { cell.textContent = 'Synthetic changed object'; }")
        raise kkp_browser.BrowserTimeout('Synthetic Next timeout')

    def record(event, **fields):
        if event == 'kkp.pagination_recovery':
            outcomes.append(fields['kkp_pagination_recovery'])

    monkeypatch.setattr(verifier, '_click_next', occasionally_times_out)
    monkeypatch.setattr(kkp_browser.diagnostics, 'record', record)
    if mode in ('changed', 'unsettled'):
        reason = 'grid_changed' if mode == 'changed' else 'grid_next_unsettled'
        with pytest.raises(KkpRefused, match=reason):
            verifier.verifier_snapshot()
    else:
        rows = verifier.verifier_snapshot()
        assert rows.total() == 11
        assert {row.identifier for row in rows} == {f'synthetic-{index}' for index in range(1, 12)}
    assert visits == (2 if mode in ('reload', 'unsettled') else 1)
    assert len(attempts) == attempted_clicks
    assert outcomes == recoveries
    assert verifier.frame.evaluate('window.clicks') == 0
    assert not verifier.dispatch_attempted


def test_kkp_confirmation_and_outputless_complete_cannot_cross_operation_protocols():
    request = {'job_id': 'synthetic', 'type': 'kkp_required', 'percent': 5,
               'request_id': 'f' * 32}
    complete = {'job_id': 'synthetic', 'type': 'terminal', 'status': 'COMPLETE', 'percent': 100}
    for event in (request, complete):
        assert parse_event(json.dumps(event), 'synthetic', operation='kkp') == event
        assert parse_event(json.dumps(event), 'synthetic', operation='export') is None
        assert parse_event(json.dumps(event), 'synthetic', operation='faktur') is None
    assert parse_event(json.dumps({**complete, 'output': 'fake/path'}), 'synthetic', operation='kkp') is None


def test_kkp_starts_the_owned_worker_with_case_and_account_in_the_private_command(tmp_path, monkeypatch):
    controller = JobController(tmp_path, lambda _event: None)
    settings = {'url': _CASE, 'start': '2025-01', 'end': '2025-12', 'taxes': ['ppn']}
    captured = []

    def spawn(arguments, browser, headless, operation, *, start_payload):
        captured.append((arguments, browser, headless, operation, start_payload))
        return 'synthetic'

    monkeypatch.setattr(controller, '_start_worker', spawn)
    assert controller.start_kkp(settings, 'chrome', False, account='synthetic') == 'synthetic'
    assert captured == [(['--kkp'], 'chrome', False, 'kkp',
                         {'input': settings, 'account': 'synthetic'})]


@pytest.mark.parametrize('mode', [
    'authorized_home', 'authorized_search', 'login_required', 'repeated_home', 'different_case',
])
def test_kkp_verifier_only_recovers_once_via_an_exact_authorized_route(context, mode):
    from spt_desktop.auth import CORETAX_ORIGIN, HOME_PATH, SEARCH_URL

    home = CORETAX_ORIGIN + HOME_PATH
    unrelated = _CASE.replace('aaaaaaaa', 'bbbbbbbb', 1)
    sign_in = 'https://example.invalid/login'
    landing = {'authorized_search': SEARCH_URL, 'different_case': unrelated}.get(mode, home)
    page = context.new_page()
    visits = []

    def redirect(route, target):
        # A separate navigation is intercepted again. Chromium can follow an
        # HTTP redirect outside the synthetic route handler.
        route.fulfill(content_type='text/html', body=(
            f'<script>setTimeout(() => location.replace({json.dumps(target)}), 100);</script>'
        ))

    def serve(route):
        url = route.request.url
        if route.request.is_navigation_request():
            visits.append(url)
        if url == _CASE and (visits.count(_CASE) == 1 or mode == 'repeated_home'):
            redirect(route, landing)
        elif url == _CASE:
            route.fulfill(content_type='text/html', body=_HOST.format(frame=_FRAME))
        elif url == SEARCH_URL and mode == 'login_required':
            redirect(route, sign_in)
        elif url == SEARCH_URL:
            route.fulfill(content_type='text/html', body='<input id="ObjectPermitNumber">')
        elif url == _FRAME:
            route.fulfill(content_type='text/html', body=_COMPONENT)
        else:
            route.fulfill(content_type='text/html', body='<p>Synthetic route</p>')

    context.route('**/*', serve)
    if mode in {'authorized_home', 'authorized_search'}:
        portal = WorkingPaperPage.open_verifier(page, _CASE, lambda: None, expected_frame=_FRAME)
        assert page.url == _CASE
        assert not portal.snapshot()
        assert portal.frame.evaluate('window.clicks') == 0
        expected = [_CASE, home] if mode == 'authorized_home' else [_CASE]
        assert visits == [*expected, SEARCH_URL, _CASE, _FRAME]
    else:
        with pytest.raises(KkpRefused, match='route_changed'):
            WorkingPaperPage.open_verifier(page, _CASE, lambda: None, expected_frame=_FRAME)
        expected = {
            'login_required': [_CASE, home, SEARCH_URL, sign_in],
            'repeated_home': [_CASE, home, SEARCH_URL, _CASE, home],
            'different_case': [_CASE, unrelated],
        }
        assert visits == expected[mode]


def test_kkp_verifier_inherits_browser_session_and_reads_the_same_case(context):
    page = context.new_page()
    context.route('**/*', lambda route: route.fulfill(content_type='text/html', body=(
        _HOST.format(frame=_FRAME) if route.request.url == _CASE else _COMPONENT
    )) if route.request.url in (_CASE, _FRAME) else route.abort())
    primary = WorkingPaperPage(page, _CASE, lambda: None)
    baseline = primary.snapshot()
    page.evaluate("() => sessionStorage.setItem('kkp-test-marker', 'synthetic')")
    primary.open_form()

    tab = primary.open_verifier_tab()
    assert tab.evaluate("() => window.opener === null")
    verifier = WorkingPaperPage.open_verifier(tab, _CASE, lambda: None, expected_frame=primary.frame_url)
    assert tab.evaluate("() => sessionStorage.getItem('kkp-test-marker')") == 'synthetic'
    assert verifier.snapshot() == baseline
    assert primary.form.is_visible()
    assert primary.frame.evaluate('window.clicks') == 0
