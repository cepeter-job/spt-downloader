"""Opt-in, read-only MPN period/page-size experiment; never publication evidence."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import os
import time

from playwright.sync_api import Error as PlaywrightError

from coretax_mpn import (DEBIT_NONZERO_INVENTORY, MAX_BODY, MpnSafetyError, MpnUnsupported,
                         _identity, _mpn_directories, _source_digest, captured_catalogs, decode_mpn,
                         mpn_custody, mpn_parent_filters_match, mpn_parent_matches_scope,
                         period_code_year, rounded_terminal_total, source_integer,
                         validate_page_total, validate_terminal_probe)
from spt_desktop.output_windows import DirectoryGuard

PROBE_ORIGIN = 'period-probe-diagnostic-v1'
PROBE_BUDGET = 32 * 1024 * 1024


def period_plan(raw, year):
    """Derive candidates from complete original PERIOD code inventory, not 12+1."""
    if type(year) is not int or not 1900 <= year <= 2100:
        raise MpnUnsupported('MPN period probe year is unsupported')
    labels, inventories = captured_catalogs(decode_mpn(raw), include_codes=True)
    all_codes = inventories.get('PERIOD')
    if not all_codes:
        raise MpnUnsupported('MPN period probe catalog inventory is unavailable')
    codes = sorted(code for code in all_codes if period_code_year(code) == year)
    if not codes or len(codes) > 128:
        raise MpnUnsupported('MPN period probe catalog candidate count is unsupported')
    return {'codes': codes, 'catalog_codes': len(all_codes),
            'catalog_binding': _source_digest({'codes': sorted(all_codes), 'labels': labels['PERIOD']}),
            'unclassified_codes': sum(period_code_year(code) is None for code in all_codes),
            'missing_labels': sum(code not in labels['PERIOD'] for code in codes)}


def period_rule(codes):
    """Candidate OR-equality serializer from SPT grid; Accounting unproved."""
    if not isinstance(codes, list) or not codes or len(codes) > 128:
        raise MpnUnsupported('MPN period probe candidate list is unsupported')
    if any(period_code_year(code) is None for code in codes) or len(set(codes)) != len(codes):
        raise MpnUnsupported('MPN period probe candidate code is unsupported')
    return {'PropertyName': 'PeriodCode', 'CaseSensitive': True, 'AsString': False,
            'MatchMode': 'equals' if len(codes) == 1 else 'any' + '-equals' * len(codes),
            'Value': codes[0] if len(codes) == 1 else list(codes)}


def baseline(run, folder):
    """Read only held, COMPLETE all-year originals; never use a rejected response."""
    value = run.get('mpn', {})
    if not run.get('complete') or value.get('status') != 'COMPLETE':
        raise MpnUnsupported('MPN period probe requires a complete baseline')
    bindings = {b['path']: b for b in value['bindings']}
    parents, catalog, first_query = {}, None, None
    with mpn_custody(run, folder) as readers:
        for item, stream in readers:
            stream.seek(0)
            raw = stream.read(MAX_BODY + 1)
            binding = bindings[item['path']]
            if binding['kind'] == 'catalog':
                catalog = raw
            elif binding['kind'] == 'list':
                if first_query is None:
                    first_query = deepcopy(binding['request'])
                for row in decode_mpn(raw)['Payload']['Data']:
                    identifier = row['RecordId']
                    if identifier in parents:
                        raise MpnUnsupported('MPN period probe baseline contains duplicate parents')
                    parents[identifier] = (row.get('PeriodCode'), _source_digest(row))
    if (catalog is None or first_query is None or first_query['First'] != 0
            or not mpn_parent_filters_match(first_query, inventory_scope=DEBIT_NONZERO_INVENTORY)
            or len(parents) != value['headers']):
        raise MpnUnsupported('MPN period probe baseline catalog/coverage unavailable')
    plan = period_plan(catalog, run['year'])
    wanted = {identifier: digest for identifier, (code, digest) in parents.items()
              if period_code_year(code) in (None, run['year'])}
    missing = sum(code not in plan['codes'] for code, _ in parents.values()
                  if period_code_year(code) in (None, run['year']))
    return plan, {identifier: digest for identifier, (_, digest) in parents.items()}, wanted, missing, first_query


def page_contract(payload, first, size, previous, mode):
    """No inferred terminal closure: rounded short pages need one empty next read."""
    total = source_integer(payload.get('TotalRecords'))
    rows = payload.get('Data')
    if not isinstance(rows, list):
        raise MpnUnsupported('MPN period probe payload is unsupported')
    if first == 0:
        mode = ('frontier-v1' if payload.get('Index', False) is None
                and (len(rows) == size and total == size+1
                     or len(rows) < size and total == size) else 'fixed-v1')
    if mode == 'frontier-v1' and len(rows) < size and total == first+size:
        rounded_terminal_total(payload, first, size, previous)
        return mode, total, 'rounded'
    validate_page_total(payload, first, size, previous, mode=mode)
    return mode, total, 'terminal' if first+len(rows) == total else 'continue'


def compare(expected, actual):
    return {'expected_parents': len(expected), 'actual_parents': len(actual),
            'missing': len(expected.keys() - actual.keys()),
            'extra': len(actual.keys() - expected.keys()),
            'changed': sum(expected[key] != actual[key] for key in expected.keys() & actual.keys()),
            'match': expected == actual}


def scan(ui, expected, plan, directory, *, scoped, max_pages, baseline_query=None, baseline_pins=None):
    """Fresh owned Accounting UI, one bounded sequential diagnostic scan."""
    started = time.monotonic()
    if baseline_query is not None:
        ui.observer.experimental_baseline = deepcopy(baseline_query)
        ui.observer.diagnostic_directory = directory
    ui.open()
    if baseline_query is not None and (
            not ui.list_snapshot.get('experimental_anchor') or ui.pins != baseline_pins):
        raise MpnSafetyError('MPN experimental source pins or Search anchor changed')
    ui._freeze_catalog()
    if ui.reference_raw is None:
        ui._acquire_reference(ui.list_snapshot)
    current = period_plan(ui.reference_raw, ui.run['year'])
    if current != plan:
        raise MpnSafetyError('MPN period probe catalog plan changed')
    initial = deepcopy(baseline_query if baseline_query is not None else ui.list_snapshot['request'])
    if initial['First'] != 0 or not mpn_parent_filters_match(initial, inventory_scope=DEBIT_NONZERO_INVENTORY):
        raise MpnSafetyError('MPN period probe initial scope changed')
    initial['Rows'] = 50
    if scoped:
        initial['Filters'].append(period_rule(plan['codes']))
    ui.period_probe_enabled = True
    ui.period_probe_query = deepcopy(initial)
    collected, receipts = {}, []
    total_bytes = 0
    out_of_year = unknown_period = not_in_candidate = 0
    first, previous, mode, actual_count, rounded = 0, None, None, 0, False
    with DirectoryGuard() as guard:
        guard.include(_mpn_directories(directory))
        for index in range(min(max_pages, 1000)):
            query = {**initial, 'First': first}
            snapshot = ui._direct_page('list', query, ui.list_snapshot, period_probe=True)
            if (not snapshot.get('diagnostic_only') or snapshot.get('origin') != PROBE_ORIGIN
                    or snapshot['request'] != query or snapshot['first'] != first
                    or snapshot['page_size'] != 50):
                raise MpnSafetyError('MPN experimental page binding changed')
            raw = snapshot['raw']
            body = decode_mpn(raw)
            if body.get('IsSuccessful') is not True:
                raise MpnUnsupported('MPN experimental page unsuccessful')
            payload = body['Payload']
            rows = payload['Data']
            # Store only safe, same-taxpayer original responses. Even a page
            # that fails the count/terminal/duplicate contract stays private,
            # with an explicit diagnostic state and never a capture binding.
            if (not isinstance(rows, list) or any(
                    not isinstance(row, dict)
                    or row.get('TaxpayerAggregateIdentifier') != ui.taxpayer
                    or row.get('TaxpayerTIN') != ui.run['npwp'] for row in rows)):
                raise MpnSafetyError('MPN experimental response owner is unproved')
            total_bytes += len(raw)
            if total_bytes > PROBE_BUDGET:
                raise MpnUnsupported('MPN experimental byte cap reached')
            name = f'{index+1:06d}.json'
            with (directory / name).open('xb') as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            receipt = {'path': name, 'sha256': hashlib.sha256(raw).hexdigest(),
                       'bytes': len(raw), 'request': query, 'state': 'unvalidated',
                       'actual_rows': len(rows)}
            receipts.append(receipt)
            from coretax_browser import _atomic_checkpoint
            receipt_path = directory / 'diagnostic-receipt.json'
            _atomic_checkpoint(receipt_path, {'pages': receipts})
            try:
                receipt['literal_total'] = source_integer(payload['TotalRecords'])
                if rounded:
                    validate_terminal_probe(payload, first, 50, actual_count)
                    state = 'empty-probe'
                else:
                    mode, previous, state = page_contract(payload, first, 50, previous, mode)
                for row in rows:
                    identifier = row.get('RecordId')
                    if (not _identity(identifier) or identifier in collected
                            or row.get('IsCancelled') is not False
                            or not mpn_parent_matches_scope(row, DEBIT_NONZERO_INVENTORY)):
                        raise MpnSafetyError('MPN experimental row identity/scope changed')
                    collected[identifier] = _source_digest(row)
                    year = period_code_year(row.get('PeriodCode'))
                    out_of_year += int(year is not None and year != ui.run['year'])
                    unknown_period += int(year is None)
                    not_in_candidate += int(row.get('PeriodCode') not in plan['codes'])
                receipt['state'] = state
            except (MpnSafetyError, MpnUnsupported) as error:
                receipt.update(state='rejected', failure_type=type(error).__name__)
                raise
            finally:
                _atomic_checkpoint(receipt_path, {'pages': receipts})
            ui.list_snapshot = snapshot
            actual_count += len(rows)
            if state in ('terminal', 'empty-probe'):
                ui.finish()
                result = compare(expected, collected)
                result.update(pages=len(receipts), seconds=round(time.monotonic()-started, 2),
                              out_of_year=out_of_year, unknown_period=unknown_period,
                              not_in_candidate=not_in_candidate, complete_scan=True)
                if scoped and (out_of_year or unknown_period or not_in_candidate):
                    result['match'] = False
                return result
            if state == 'rounded':
                rounded = True
                first += 50
            else:
                first += len(rows)
    raise MpnUnsupported('MPN experimental page cap reached')


def run_period_probe(page, run, folder, *, max_pages):
    """Baseline remains COMPLETE; experimental results are isolated and explicit."""
    from coretax_mpn_ui import AccountingUI
    from coretax_browser import _atomic_checkpoint
    root = Path(folder) / 'mpn-period-probe'
    with DirectoryGuard() as guard:
        guard.include(_mpn_directories(root.parent))
        root.mkdir(exist_ok=False)
        guard.include(_mpn_directories(root))
        report = {'format': 'mpn-period-probe-v1', 'production_scope_changed': False}
        phase = 'baseline'
        try:
            plan, all_parents, wanted, missing, first_query = baseline(run, folder)
            report.update(catalog_codes=plan['catalog_codes'], year_codes=len(plan['codes']),
                          unclassified_codes=plan['unclassified_codes'], missing_labels=plan['missing_labels'],
                          baseline_uncovered_parents=missing, baseline_parents=len(all_parents),
                          baseline_year_parents=len(wanted))
            for name, scoped, expected in (('all-years-50', False, all_parents),
                                           ('period-or-50', True, wanted)):
                phase = name
                if scoped and missing:
                    report[name] = {'status': 'BLOCKED_CATALOG_COVERAGE'}
                    break
                directory = root / name
                directory.mkdir(exist_ok=False)
                guard.include(_mpn_directories(directory))
                probe_run = {**run, 'mpn': {'inventory_scope': DEBIT_NONZERO_INVENTORY}}
                with AccountingUI(page, probe_run, directory) as ui:
                    result = scan(ui, expected, plan, directory, scoped=scoped, max_pages=max_pages,
                                  baseline_query=first_query, baseline_pins=run['mpn']['source_pins'])
                report[name] = {'status': 'MATCH' if result['match'] else 'MISMATCH', **result}
                if not result['match']:
                    break
            report['status'] = ('MATCH' if report.get('period-or-50', {}).get('status') == 'MATCH'
                                else 'NOT_PROVEN')
        except (MpnUnsupported, MpnSafetyError, PlaywrightError, OSError) as error:
            report.update(status='NOT_PROVEN', failed_phase=phase, failure_type=type(error).__name__)
        _atomic_checkpoint(root / 'summary.json', report)
    print('MPN period/page-size experiment:', json.dumps(report, ensure_ascii=False))
    return report
