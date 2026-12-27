"""C consumer seam. Shared TX producer substitution is explicit, not acceptance."""
from copy import deepcopy
import json

import pytest
from openpyxl import load_workbook

import coretax
import coretax_browser as driver
import coretax_corporate_projection as projection
import coretax_corporate_projection_l10c as l10c_slice
import coretax_json as adapter
from test_corporate_l10c_candidate_export import envelope
from test_corporate_l7_native import selected, packet, bindings as legacy_bindings
from test_corporate_l10c_lifetime import proof as history
import support_json_corpus as corpus

COUNTRY = adapter.CORPORATE_COUNTRY_REFERENCE_URL
TRANSACTION = corpus.ORIGIN + '/referencedata/api/currentreferencedata/id-ID/TRANSACTION_TYPE'
ROUTE = corpus.ORIGIN + '/returnsheets/id-ID/corporate-income-tax-return/' + '/'.join((
    corpus.TAXPAYER_ID, corpus.RECORD_ID, 'ICT_RCIT', corpus.AGGREGATE_ID)) + '?view=true'


def catalog(kind, code, description):
    return [{'ReferenceDataType': kind, 'language': 'id-ID', 'Details': [
        {'Code': code, 'CodeDescription': description, 'ValidFrom': None, 'ValidTo': None}]}]


@pytest.fixture
def consumer_contract(monkeypatch):
    # The shared owner already registers TRANSACTION_TYPE as a reviewed
    # reference kind, so no producer substitution is needed. This fixture is
    # retained only to keep the existing test signatures stable.
    yield


def inputs():
    value = envelope()
    current = json.loads(value['Payload']['CurrentFormData'])
    current['MainFormData']['IsTransactionWithRelated'] = corpus.Number('1')
    value['Payload']['CurrentFormData'] = corpus.wire(current)
    packets = [packet(value)]
    for sequence, endpoint, payload in (
        (2, COUNTRY, catalog('COUNTRY_CODE', 'SYN_COUNTRY', 'SYNTHETIC COUNTRY DESCRIPTION')),
        (3, TRANSACTION, catalog('TRANSACTION_TYPE', 'SYN_TRANSACTION', 'SYNTHETIC TRANSACTION DESCRIPTION'))):
        item = corpus.packet({'IsSuccessful': True, 'Payload': payload}, sequence, endpoint=endpoint)
        item['context'].update(method='GET', request_json=None)
        packets.append(item)
    record = selected()
    fact = history()
    fact.update(attempt=corpus.ATTEMPT, record_id=record['record_id'], source_url=record['list_url'], detail_url=ROUTE)
    component = {'kind': 'corporate-submitted-spa-v1', 'attempt': corpus.ATTEMPT,
        'record_id': record['record_id'], 'source_url': record['list_url'], 'detail_url': ROUTE,
        'transition_count': 1, 'same_document': True, 'source_owner': True, 'detail_owner': True}
    for item in packets:
        item['context'].update(frame_url=ROUTE, component_lifetime=deepcopy(component),
                               corporate_l10c_lifetime=deepcopy(fact))
    observed = [legacy_bindings()[0], {'name': 'L10-C', 'paths': [['L10cFormData']], 'grids': [],
        'projection': {'kind': 'corporate-l10c-v1', 'builds': dict(projection.L11C_BUILD_DIGESTS),
            'route': ROUTE, 'locale': 'id-ID', 'timezone': 'Asia/Jakarta',
            'visibility_binding': 'current-induk-enabled-v1',
            'references': [{'endpoint': COUNTRY, 'method': 'GET', 'sequences': [2]},
                           {'endpoint': TRANSACTION, 'method': 'GET', 'sequences': [3]}],
            'tables': [{'component': 'rsh-citr-l10c-grid1', 'headers': list(l10c_slice.L10C_HEADERS),
                        'footer_spans': []}]}}]
    return packets, record, observed


def test_populated_consumer_dispatch_binds_original_catalogs_and_keeps_control_mapping_partial(
        consumer_contract, tmp_path):
    packets, record, observed = inputs()
    before = deepcopy((packets, record, observed))
    result = adapter.adapt_corporate_detail(packets, record, corpus.SCOPE, observed)
    assert result['eligible'], result['reason']
    assert (packets, record, observed) == before
    section, = [section for section in result['sections'] if section['name'] == 'L10-C']
    assert section['tables'][0]['rows'][0][1:] == section['tables'][0]['rows'][1][1:]
    assert section['tables'][0]['rows'][0][-1] == '1.234,125'
    assert section['projection_complete'] is False
    report, = [p for p in result['provenance']['projections'] if p['form'] == 'L10-C']
    assert any(e['response_sequence'] == 3 and e['value'] == 'SYNTHETIC TRANSACTION DESCRIPTION'
               for e in report['values'])
    assert any(e['response_sequence'] == 1 and e['path'] == ['TIN'] for e in report['values'])
    assert any(e['response_sequence'] == 1 and e['path'] == ['PeriodYear'] for e in report['values'])
    record.update(capture_complete=True, sections=[section])
    run = {'npwp': corpus.NPWP, 'year': 2025, 'year_basis': 'period', 'inventory_complete': True,
           'complete': True, 'errors': [], 'records': [record]}
    coretax.save_output(run, tmp_path)
    coretax.verify_outputs(run, tmp_path)
    name, = [name for name in run['output_files'] if name != 'resume.xlsx']
    book = load_workbook(tmp_path / name)
    try:
        assert book['L10-C']['E3'].value == book['L10-C']['E4'].value == 1234.125
        assert book['L10-C']['C3'].value == 'SYNTHETIC TRANSACTION DESCRIPTION'
        assert book['L10-C'].max_row == 4
    finally:
        book.close()
    mapping, = [r for r in run['template_mapping'] if r['form'] == 'L10-C']
    assert not mapping['complete'] and mapping['unmapped_fields'] == 3


@pytest.mark.parametrize('defect', ['labels-override', 'missing-history', 'pin-null', 'pin-mismatch',
    'locale', 'route', 'previous', 'main-choice', 'outer-choice', 'footer', 'missing-reference',
    'bad-sequence', 'induk-order', 'source-shape'])
def test_c_consumer_refuses_unproved_capabilities_without_label_or_control_loss(consumer_contract, defect):
    packets, record, observed = inputs()
    proof = observed[1]['projection']
    if defect == 'labels-override': proof['labels'] = {'SYN_TRANSACTION': 'FORGED DESCRIPTION'}
    elif defect == 'missing-history':
        for item in packets: del item['context']['corporate_l10c_lifetime']
    elif defect == 'pin-null': proof['builds'] = dict.fromkeys(proof['builds'])
    elif defect == 'pin-mismatch': proof['builds'][projection.MAIN_SOURCE] = '0' * 64
    elif defect == 'locale': proof['locale'] = 'en-US'
    elif defect == 'route': proof['route'] += '&history=true'
    elif defect == 'footer': proof['tables'][0]['footer_spans'] = [[4, 1]]
    elif defect == 'missing-reference': proof['references'].pop()
    elif defect == 'bad-sequence': proof['references'][1]['sequences'] = [99]
    elif defect == 'induk-order': observed.reverse()
    else:
        value = envelope()
        current = json.loads(value['Payload']['CurrentFormData'])
        current['MainFormData']['IsTransactionWithRelated'] = corpus.Number('0' if defect == 'main-choice' else '1')
        if defect == 'previous': value['Payload']['PreviousFormData'] = '{}'
        elif defect == 'outer-choice': value['Payload']['IsTransactionWithRelated'] = None
        elif defect == 'source-shape': current['L10cFormData']['SYNTHETIC_UNKNOWN'] = None
        value['Payload']['CurrentFormData'] = corpus.wire(current)
        changed = packet(value)
        changed['context'].update({key: deepcopy(packets[0]['context'][key]) for key in
            ('frame_url', 'component_lifetime', 'corporate_l10c_lifetime')})
        packets[0] = changed
    result = adapter.adapt_corporate_detail(packets, record, corpus.SCOPE, observed)
    assert not result['eligible'] and result['sections'] == []


@pytest.mark.parametrize('defect,expected', [
    ('capture_api', 'history_capture_api'),
    ('source_controls', 'history_source_controls'),
    ('grid_structure', 'history_grid_structure'),
    ('bind_start', 'history_bind_start_unknown'),
    ('bind_end', 'history_bind_end_unknown'),
    ('lifetime', 'history_lifetime'),
])
def test_l10c_history_subreason_matrix(tmp_path, defect, expected):
    """Each history predicate independently yields its fixed subreason, a None
    offer, and no downstream progression. Synthetic fixtures only."""
    import coretax_corporate as observer
    from spt_desktop import diagnostics
    inspect = getattr(observer, '_observe_l10c_projection', None)
    assert callable(inspect)

    class Node:
        def __init__(self, selector=''): self.selector = selector
        def locator(self, selector): return Node(selector)
        def count(self):
            if defect == 'source_controls' and 'PeriodYear' in self.selector:
                return 0
            if defect == 'grid_structure' and 'ui-grid-offline' in self.selector:
                return 0
            return 2 if self.selector.startswith('p-radiobutton') else 1
        def evaluate(self, script):
            return {'headers': list(l10c_slice.L10C_HEADERS), 'footer_spans': []}

    class Page:
        url = ROUTE
        def evaluate(self, script, url=None, **kwargs):
            if 'AbortController' in script:
                return None
            if url is not None:
                return projection.L10C_BUILD_DIGESTS[url]
            return {'locale': 'id-ID', 'timezone': 'Asia/Jakarta'}

    class Capture:
        def bind_l10c_structure(self, *args, **kwargs):
            phase = kwargs.get('phase')
            if defect == 'bind_start' and phase == 'start':
                return False
            if defect == 'bind_end' and phase == 'end':
                return False
            return True
        def observe_l10c_lifetime(self, **kwargs):
            return None if defect == 'lifetime' else {'kind': 'corporate-l10c-spa-v1'}
        def request_observations(self):
            return [{'url': endpoint, 'method': 'GET', 'request_json': None, 'sequence': sequence}
                    for endpoint, sequence in ((COUNTRY, 2), (TRANSACTION, 3))]

    capture = Capture()
    if defect == 'capture_api':
        capture = type('NoBind', (), {'observe_l10c_lifetime': lambda self, **kw: {'kind': 'x'}})()
    with diagnostics.session(tmp_path, 'worker') as log:
        result = inspect(Page(), Node(), Node(), Node(), capture, None)
        assert log.flush()
    assert result is None
    rows = [json.loads(line) for f in sorted((tmp_path / 'logs').glob('diag-*.jsonl'))
            for line in f.read_text(encoding='utf-8').splitlines()]
    gates = [r.get('corporate_l10c_detail_gate') for r in rows
             if r.get('event') == 'corporate.l10c_detail_gate']
    assert gates == [expected]


@pytest.mark.parametrize('reviewed_controls', [False, True])
def test_l10c_history_success_emits_no_gate(tmp_path, monkeypatch, reviewed_controls):
    """A clean history offers the proof and records no gate diagnostic."""
    import coretax_corporate as observer
    from spt_desktop import diagnostics
    inspect = getattr(observer, '_observe_l10c_projection', None)
    assert callable(inspect)
    builds = dict(projection.L10C_CONTROL_BUILDS if reviewed_controls else projection.L10C_BUILD_DIGESTS)
    monkeypatch.setattr(observer, '_current_pins', lambda: (tuple(builds), builds))

    class Node:
        def __init__(self, selector=''): self.selector = selector
        def locator(self, selector): return Node(selector)
        def count(self): return 2 if self.selector.startswith('p-radiobutton') else 1
        def evaluate(self, script):
            return {'headers': list(l10c_slice.L10C_HEADERS), 'footer_spans': []}

    class Page:
        url = ROUTE
        def evaluate(self, script, url=None, **kwargs):
            if 'AbortController' in script:
                return None
            if url is not None:
                return builds[url]
            return {'locale': 'id-ID', 'timezone': 'Asia/Jakarta'}

    class Capture:
        def bind_l10c_structure(self, *args, **kwargs): return True
        def observe_l10c_lifetime(self, **kwargs): return {'kind': 'corporate-l10c-spa-v1'}
        def request_observations(self):
            return [{'url': endpoint, 'method': 'GET', 'request_json': None, 'sequence': sequence}
                    for endpoint, sequence in ((COUNTRY, 2), (TRANSACTION, 3))]

    with diagnostics.session(tmp_path, 'worker') as log:
        result = inspect(Page(), Node(), Node(), Node(), Capture(), None)
        assert log.flush()
    assert result is not None and result['kind'] == (l10c_slice.L10C_CONTROL_KIND if reviewed_controls else 'corporate-l10c-v1')
    rows = [json.loads(line) for f in sorted((tmp_path / 'logs').glob('diag-*.jsonl'))
            for line in f.read_text(encoding='utf-8').splitlines()]
    assert not [r for r in rows if r.get('event') == 'corporate.l10c_detail_gate']


def test_bind_l10c_structure_records_each_refusal_reason():
    """The real DetailJsonCapture.bind_l10c_structure names each refusal point.

    Synthetic state only: no browser, no taxpayer values, no raw DOM data.
    """
    from coretax_json_capture import DetailJsonCapture

    class Locator:
        def __init__(self, fail=False): self.fail = fail
        def element_handle(self):
            if self.fail:
                raise RuntimeError('no handle')
            return object()

    def make_capture(*, lifetime=None, history=None, unavailable=False, state=None):
        cap = object.__new__(DetailJsonCapture)
        cap._l10c_history = history
        cap._l10c_unavailable = unavailable
        cap._l10c_bind_reason = None
        cap.observe_component_lifetime = lambda **kw: lifetime
        def probe(operation, check_cancel=None):
            try:
                return operation()
            except Exception:
                return None
        cap._l10c_probe = probe
        cap._l10c_state = lambda value: state
        return cap

    def bind(cap, **locators):
        args = [locators.get(k, Locator()) for k in ('form', 'grid', 'table', 'tab', 'panel')]
        return cap.bind_l10c_structure(*args, phase='start')

    # early lifetime/history precondition
    cap = make_capture(lifetime=None, history=object())
    assert bind(cap) is False and cap._l10c_bind_reason == 'lifetime_or_history'
    cap = make_capture(lifetime={'kind': 'x'}, history=None)
    assert bind(cap) is False and cap._l10c_bind_reason == 'lifetime_or_history'

    # each retained handle key
    for key in ('form', 'grid', 'table', 'tab', 'panel'):
        cap = make_capture(lifetime={'kind': 'x'}, history=object())
        assert bind(cap, **{key: Locator(fail=True)}) is False
        assert cap._l10c_bind_reason == 'handle_' + key

    # JS evaluation produced no state
    cap = make_capture(lifetime={'kind': 'x'}, history=object())
    assert bind(cap) is False and cap._l10c_bind_reason == 'state_start_eval'

    # malformed JS state
    cap = make_capture(lifetime={'kind': 'x'}, history=object())
    cap._l10c_probe = lambda operation, check_cancel=None: {'bad': 'state'}
    cap._l10c_state = DetailJsonCapture._l10c_state.__get__(cap)
    assert bind(cap) is False and cap._l10c_bind_reason == 'state_start_malformed'

    # unavailable JS state
    cap = make_capture(lifetime={'kind': 'x'}, history=object())
    cap._l10c_probe = lambda operation, check_cancel=None: {
        'available': False, 'changed': False, 'complete': False, 'why': ''}
    cap._l10c_state = DetailJsonCapture._l10c_state.__get__(cap)
    assert bind(cap) is False and cap._l10c_bind_reason == 'state_start_unavailable'

    # successful start control
    cap = make_capture(lifetime={'kind': 'x'}, history=object(),
                       state={'available': True, 'changed': False, 'complete': False, 'why': ''})
    cap._l10c_probe = lambda operation, check_cancel=None: {
        'available': True, 'changed': False, 'complete': False, 'why': ''}
    assert bind(cap) is True and cap._l10c_bind_reason is None


def test_bind_l10c_structure_end_requires_complete_state():
    """phase='end' refuses an incomplete state and names state_end."""
    from coretax_json_capture import DetailJsonCapture

    class Locator:
        def element_handle(self): return object()

    cap = object.__new__(DetailJsonCapture)
    cap._l10c_history = object()
    cap._l10c_unavailable = False
    cap._l10c_bind_reason = None
    cap.observe_component_lifetime = lambda **kw: {'kind': 'x'}
    def probe(operation, check_cancel=None):
        try:
            return operation()
        except Exception:
            return None
    cap._l10c_probe = probe
    cap._l10c_state = lambda value: value
    args = [Locator() for _ in range(5)]
    incomplete = {'available': True, 'changed': False, 'complete': False, 'why': ''}
    cap._l10c_probe = lambda operation, check_cancel=None: incomplete
    cap._l10c_state = lambda value: incomplete
    assert cap.bind_l10c_structure(*args, phase='end') is False
    assert cap._l10c_bind_reason == 'state_end_incomplete'
    cap._l10c_bind_reason = None
    complete = {'available': True, 'changed': False, 'complete': True, 'why': ''}
    cap._l10c_probe = lambda operation, check_cancel=None: complete
    cap._l10c_state = lambda value: complete
    assert cap.bind_l10c_structure(*args, phase='end') is True
    assert cap._l10c_bind_reason is None


def test_l10c_history_routes_real_bind_reason_to_jsonl(tmp_path):
    """A real _l10c_bind_reason flows through _observe_l10c_history to the JSONL."""
    import coretax_corporate as observer
    from spt_desktop import diagnostics
    inspect = getattr(observer, '_observe_l10c_projection', None)
    assert callable(inspect)

    class Node:
        def __init__(self, selector=''): self.selector = selector
        def locator(self, selector): return Node(selector)
        def count(self): return 2 if self.selector.startswith('p-radiobutton') else 1
        def evaluate(self, script):
            return {'headers': list(l10c_slice.L10C_HEADERS), 'footer_spans': []}

    class Page:
        url = ROUTE
        def evaluate(self, script, url=None, **kwargs):
            if 'AbortController' in script:
                return None
            if url is not None:
                return projection.L10C_BUILD_DIGESTS[url]
            return {'locale': 'id-ID', 'timezone': 'Asia/Jakarta'}

    class Capture:
        _l10c_bind_reason = 'handle_grid'
        def bind_l10c_structure(self, *args, **kwargs): return False
        def observe_l10c_lifetime(self, **kwargs): return {'kind': 'x'}
        def request_observations(self): return []

    with diagnostics.session(tmp_path, 'worker') as log:
        result = inspect(Page(), Node(), Node(), Node(), Capture(), None)
        assert log.flush()
    assert result is None
    rows = [json.loads(line) for f in sorted((tmp_path / 'logs').glob('diag-*.jsonl'))
            for line in f.read_text(encoding='utf-8').splitlines()]
    gates = [r.get('corporate_l10c_detail_gate') for r in rows
             if r.get('event') == 'corporate.l10c_detail_gate']
    assert gates == ['history_bind_start_handle_grid']


def test_bind_eval_failure_blocks_later_lifetime_candidate():
    """A failed h.bind(args) evaluation keeps the history unavailable so a
    later lifetime sample cannot offer a candidate (fail-closed)."""
    from coretax_json_capture import DetailJsonCapture

    class Locator:
        def element_handle(self): return object()

    class History:
        def __init__(self): self.calls = 0
        def evaluate(self, script, args=None):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError('bind evaluation failed')
            return {'available': True, 'changed': False, 'complete': True, 'why': ''}

    cap = object.__new__(DetailJsonCapture)
    cap._l10c_history = History()
    cap._l10c_unavailable = False
    cap._l10c_bind_reason = None
    cap._l10c_state_reason = None
    cap._l10c_offered = False
    cap.observe_component_lifetime = lambda **kw: {'kind': 'x'}
    cap._cancel = lambda check_cancel=None: None
    def probe(operation, check_cancel=None):
        try:
            return operation()
        except Exception:
            return None
    cap._l10c_probe = probe
    args = [Locator() for _ in range(5)]
    assert cap.bind_l10c_structure(*args, phase='start') is False
    assert cap._l10c_bind_reason == 'state_start_eval'
    assert cap._l10c_unavailable is True
    # The history is still functional, but the failed binding forbids a candidate.
    assert cap.observe_l10c_lifetime() is None
    assert cap._l10c_offered is False


@pytest.mark.parametrize('defect', [None, 'environment', 'provider', 'reference', 'history', 'table'])
def test_observer_descriptor_consumer_contract_without_claiming_loaded_portal_custody(
        consumer_contract, defect):
    import coretax_corporate as observer
    inspect = getattr(observer, '_observe_l10c_projection', None)
    assert callable(inspect), 'Source-only RED: no C projection observer dispatch'

    class Node:
        def __init__(self, selector=''): self.selector = selector
        def locator(self, selector): return Node(selector)
        def count(self):
            if defect == 'history' and 'PeriodYear' in self.selector:
                return 0
            return 2 if self.selector.startswith('p-radiobutton') else 1
        def evaluate(self, script):
            if defect == 'table':
                return {'headers': ['WRONG'], 'footer_spans': []}
            return {'headers': list(l10c_slice.L10C_HEADERS), 'footer_spans': []}

    class Page:
        url = ROUTE
        def evaluate(self, script, url=None, **kwargs):
            if 'AbortController' in script:
                return None
            if url is not None:
                return None if defect == 'provider' else projection.L10C_BUILD_DIGESTS[url]
            return {'locale': 'en-US' if defect == 'environment' else 'id-ID', 'timezone': 'Asia/Jakarta'}

    class Capture:
        def bind_l10c_structure(self, *args, **kwargs): return True
        def observe_l10c_lifetime(self, **kwargs): return {'kind': 'corporate-l10c-spa-v1'}
        def request_observations(self):
            return [{'url': endpoint, 'method': 'GET', 'request_json': None, 'sequence': sequence}
                    for endpoint, sequence in ((COUNTRY, 2), (TRANSACTION, 3))
                    if not (defect == 'reference' and endpoint == TRANSACTION)]

    result = inspect(Page(), Node(), Node(), Node(), Capture(), None)
    assert (result is not None) is (defect is None)
    if result is not None:
        assert result['kind'] == 'corporate-l10c-v1'
        assert {tuple(ref['sequences']) for ref in result['references']} == {(2,), (3,)}


def test_mixed_c_fact_is_fatal_before_consumer_fallback(consumer_contract):
    packets, record, observed = inputs()
    packets[2]['context']['corporate_l10c_lifetime']['attempt'] = 'b' * 32
    with pytest.raises(adapter.JsonSafetyError):
        adapter.adapt_corporate_detail(packets, record, corpus.SCOPE, observed)


@pytest.mark.parametrize('defect', [None, 'contract', 'row', 'cell', 'control', 'reference',
                                    'presence', 'invented-footer', 'mapping', 'sequence', 'kind'])
def test_l10c_closed_contract(consumer_contract, defect):
    raw, record, forms = inputs()
    result = adapter.adapt_corporate_detail(raw, record, corpus.SCOPE, forms)
    assert result['eligible'] and result['coverage']['complete'], result['reason']
    assert driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)
    section = next(s for s in result['sections'] if s['name'] == 'L10-C')
    table = section['tables'][0]
    report = next(p for p in result['provenance']['projections'] if p['form'] == 'L10-C')
    if defect == 'contract':
        result['provenance']['field_contracts'].pop('L10-C')
    elif defect == 'row':
        table['rows'].pop(0)
    elif defect == 'cell':
        table['rows'][0][2] = 'WRONG'
    elif defect == 'control':
        report['values'].remove(next(e for e in report['values'] if e['path'][-1] == 'DeterminationOfTransactionQuestion'))
    elif defect == 'reference':
        report['values'].remove(next(e for e in report['values'] if e['response_sequence'] != 1))
    elif defect == 'presence':
        report['presence_facts'].clear()
    elif defect == 'invented-footer':
        table['footer'].append(['TOTAL'])
    elif defect == 'mapping':
        section['projection_complete'] = True
    elif defect == 'sequence':
        report['values'][0]['response_sequence'] = 2
    elif defect == 'kind':
        report['kind'] = 'unknown'
    assert driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result) is (defect is None)


@pytest.mark.parametrize('state', ['missing', 'null', 'array'])
def test_l10c_empty_body_retains_exact_source_presence(consumer_contract, state):
    raw, record, forms = inputs()
    value = json.loads(raw[0]['body'])
    current = json.loads(value['Payload']['CurrentFormData'])
    source = current[l10c_slice.L10C_ROOT]
    if state == 'missing':
        source.pop(l10c_slice.L10C_BODY)
    else:
        source[l10c_slice.L10C_BODY] = None if state == 'null' else []
    value['Payload']['CurrentFormData'] = corpus.wire(current)
    original = raw[0]['context']
    raw[0] = packet(value)
    raw[0]['context'].update({key: deepcopy(original[key]) for key in
        ('frame_url', 'component_lifetime', 'corporate_l10c_lifetime')})
    result = adapter.adapt_corporate_detail(raw, record, corpus.SCOPE, forms)
    assert result['eligible'] and result['coverage']['complete'], result['reason']
    assert driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)
    report, = [p for p in result['provenance']['projections'] if p['form'] == 'L10-C']
    entry, = [e for e in report['values'] if e['path'] == [l10c_slice.L10C_ROOT, l10c_slice.L10C_BODY]]
    assert entry['type'] == state and entry['value'] == ('[]' if state == 'array' else None)
    section, = [s for s in result['sections'] if s['name'] == 'L10-C']
    assert section['tables'][0]['rows'] == section['tables'][0]['footer'] == []
    entry['type'] = 'null' if state == 'missing' else 'missing'
    assert not driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)
