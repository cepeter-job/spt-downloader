"""MPN native period investigations and guarded production scope proof."""
from contextlib import ExitStack
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import os
import re
import time

from playwright.sync_api import Error as PlaywrightError

from coretax_mpn import (DEBIT_NONZERO_INVENTORY, MAX_BODY, MpnSafetyError, MpnUnsupported,
                         _identity, _mpn_directories, _source_digest, captured_catalogs, decode_mpn,
                         mpn_custody, mpn_parent_filters_match, mpn_parent_matches_scope,
                         period_code_year, rounded_terminal_total, source_integer,
                         validate_page_total, validate_terminal_probe,
                         LEGACY_SCOPED_ONLY_FORMAT, MPN_PROBE_PAGE_SIZE, PROBE_ORIGIN,
                         SCOPED_POST_ORIGIN, SCOPED_BOOTSTRAP_ORIGIN,
                         mpn_scoped_bootstrap_matches, mpn_scoped_filters_match)
from spt_desktop.output_windows import DirectoryGuard, locked_file

_MIN_YEAR, _MAX_YEAR = 1900, 2100
PROBE_BUDGET = 32 * 1024 * 1024


def period_plan(raw, year):
    """Derive candidates from complete original PERIOD code inventory, not 12+1."""
    if type(year) is not int or not _MIN_YEAR <= year <= _MAX_YEAR:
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
    # The experimental any-equals... spelling is not a production match mode.
    if not isinstance(codes, list) or not codes or len(codes) > 128:
        raise MpnUnsupported('MPN period probe candidate list is unsupported')
    if any(period_code_year(code) is None for code in codes) or len(set(codes)) != len(codes):
        raise MpnUnsupported('MPN period probe candidate code is unsupported')
    return {'PropertyName': 'PeriodCode', 'CaseSensitive': True, 'AsString': False,
            'MatchMode': 'equals' if len(codes) == 1 else 'any' + '-equals' * len(codes),
            'Value': codes[0] if len(codes) == 1 else list(codes)}


def held_scope_inventory(run, readers, check_cancel=None):
    """Derive the candidate query and conservative coverage from held originals."""
    value = run['mpn']
    bindings = {b['path']: b for b in value['bindings']}
    parents, catalog, first_query = {}, None, None
    for item, stream in readers:
        if check_cancel:
            check_cancel()
        binding = bindings[item['path']]
        if binding['kind'] not in ('catalog', 'list'):
            continue
        stream.seek(0)
        raw = stream.read(MAX_BODY + 1)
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
    codes = set(plan['codes'])
    missing = sum(type(code) is not str or code not in codes for code, _ in parents.values()
                  if period_code_year(code) in (None, run['year']))
    return (plan, {identifier: digest for identifier, (_, digest) in parents.items()},
            wanted, missing, first_query, hashlib.sha256(catalog).hexdigest())


def baseline(run, folder, check_cancel=None):
    """Read only held, COMPLETE all-year originals; never use a rejected response."""
    value = run.get('mpn', {})
    if not run.get('complete') or value.get('status') != 'COMPLETE':
        raise MpnUnsupported('MPN period probe requires a complete baseline')
    with mpn_custody(run, folder, check_cancel=check_cancel) as readers:
        return held_scope_inventory(run, readers, check_cancel)[:5]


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


def scan(ui, expected, plan, directory, *, scoped, max_pages, baseline_query=None, baseline_pins=None,
         candidate_rule=None, prepared=False, expected_code=None, byte_limit=PROBE_BUDGET,
         catalog_sha256=None, request_byte_limit=None, owned_bootstrap=False, check_cancel=None):
    """Use the owned Accounting UI for one bounded sequential diagnostic scan."""
    started = time.monotonic()
    if check_cancel:
        check_cancel()
    if owned_bootstrap:
        if (baseline_query is None or ui.pins != baseline_pins
                or ui.observer.latest.get('list') is not ui.list_snapshot
                or not ui.catalog_frozen or ui.reference_raw is None
                or hashlib.sha256(ui.reference_raw).hexdigest() != catalog_sha256
                or period_plan(ui.reference_raw, ui.run['year']) != plan
                or ui.list_snapshot.get('request', {}).get('TaxpayerAggregateIdentifier') != ui.taxpayer):
            raise MpnSafetyError('MPN scoped coverage bootstrap ownership changed')
    elif not prepared:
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
        if current != plan or (catalog_sha256 is not None
                               and hashlib.sha256(ui.reference_raw).hexdigest() != catalog_sha256):
            raise MpnSafetyError('MPN period probe catalog plan changed')
    elif (baseline_query is None or ui.observer.experimental_baseline != baseline_query
          or ui.pins != baseline_pins or not ui.period_probe_enabled
          or ui.list_snapshot.get('origin') != PROBE_ORIGIN or not ui.list_snapshot.get('diagnostic_only')):
        raise MpnSafetyError('MPN subsequent experimental partition ownership is unproved')
    initial = deepcopy(baseline_query if baseline_query is not None else ui.list_snapshot['request'])
    if initial['First'] != 0 or not mpn_parent_filters_match(initial, inventory_scope=DEBIT_NONZERO_INVENTORY):
        raise MpnSafetyError('MPN period probe initial scope changed')
    initial['Rows'] = MPN_PROBE_PAGE_SIZE
    if scoped or candidate_rule is not None:
        initial['Filters'].append(deepcopy(candidate_rule) if candidate_rule is not None
                                  else period_rule(plan['codes']))
    if request_byte_limit is not None:
        # Only First changes. Charge its actual width before each dispatch.
        fixed_bytes = len(json.dumps(initial, ensure_ascii=False, separators=(',', ':')).encode('utf-8')) - 1
        receipt_remaining = COVERAGE_RECEIPT_QUERY_BUDGET
    ui.period_probe_enabled = True
    ui.period_probe_query = deepcopy(initial)
    collected, receipts = {}, []
    total_bytes = 0
    out_of_year = unknown_period = not_in_candidate = wrong_code = 0
    first, previous, mode, actual_count, rounded = 0, None, None, 0, False
    with DirectoryGuard() as guard:
        guard.include(_mpn_directories(directory))
        for index in range(min(max_pages, 1000)):
            if check_cancel:
                check_cancel()
            query = {**initial, 'First': first}
            if request_byte_limit is not None:
                query_bytes = fixed_bytes + len(str(first))
                if query_bytes > request_byte_limit or query_bytes > receipt_remaining:
                    raise MpnUnsupported('MPN experimental query byte budget exceeded')
                receipt_remaining -= query_bytes
            snapshot = ui._direct_page('list', query, ui.list_snapshot, period_probe=True)
            if check_cancel:
                check_cancel()
            if (not snapshot.get('diagnostic_only') or snapshot.get('origin') != PROBE_ORIGIN
                    or snapshot['request'] != query or snapshot['first'] != first
                    or snapshot['page_size'] != MPN_PROBE_PAGE_SIZE):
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
            if total_bytes > min(PROBE_BUDGET, byte_limit):
                raise MpnUnsupported('MPN experimental byte cap reached')
            if check_cancel:
                check_cancel()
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
            if check_cancel:
                check_cancel()
            _atomic_checkpoint(receipt_path, {'pages': receipts})
            try:
                receipt['literal_total'] = source_integer(payload['TotalRecords'])
                if rounded:
                    validate_terminal_probe(payload, first, MPN_PROBE_PAGE_SIZE, actual_count)
                    state = 'empty-probe'
                else:
                    mode, previous, state = page_contract(payload, first, MPN_PROBE_PAGE_SIZE, previous, mode)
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
                    wrong_code += int(expected_code is not None and row.get('PeriodCode') != expected_code)
                receipt['state'] = state
            except (MpnSafetyError, MpnUnsupported) as error:
                receipt.update(state='rejected', failure_type=type(error).__name__)
                if check_cancel:
                    check_cancel()
                _atomic_checkpoint(receipt_path, {'pages': receipts})
                raise
            if check_cancel:
                check_cancel()
            _atomic_checkpoint(receipt_path, {'pages': receipts})
            ui.list_snapshot = snapshot
            actual_count += len(rows)
            if state in ('terminal', 'empty-probe'):
                ui.finish()
                if check_cancel:
                    check_cancel()
                result = compare(expected, collected)
                result.update(pages=len(receipts), bytes=total_bytes, seconds=round(time.monotonic()-started, 2),
                              out_of_year=out_of_year, unknown_period=unknown_period,
                              not_in_candidate=not_in_candidate, wrong_code=wrong_code, complete_scan=True)
                if scoped and (out_of_year or unknown_period or not_in_candidate or wrong_code):
                    result['match'] = False
                return result
            if state == 'rounded':
                rounded = True
                first += MPN_PROBE_PAGE_SIZE
            else:
                first += len(rows)
    raise MpnUnsupported('MPN experimental page cap reached')


def baseline_partitions(run, folder, plan, wanted, *, check_cancel=None):
    """Private exact per-code expected fingerprints, never published."""
    by_path = {b['path']: b for b in run['mpn']['bindings']}
    parts = {code: {} for code in plan['codes']}
    with mpn_custody(run, folder, check_cancel=check_cancel) as readers:
        for item, stream in readers:
            if check_cancel:
                check_cancel()
            if by_path[item['path']]['kind'] != 'list':
                continue
            stream.seek(0)
            for row in decode_mpn(stream.read(MAX_BODY+1))['Payload']['Data']:
                identifier = row['RecordId']
                if identifier in wanted and row.get('PeriodCode') in parts:
                    parts[row['PeriodCode']][identifier] = _source_digest(row)
    if {key: value for part in parts.values() for key, value in part.items()} != wanted:
        raise MpnSafetyError('MPN period partitions do not cover the held year')
    return parts


def alternative_rule(mode, codes, year):
    # Candidate only. Neither Accounting IN nor suffix behavior is assumed.
    if mode == 'reversed':
        return period_rule(list(reversed(codes)))
    if mode == 'in':
        return {**period_rule(codes), 'MatchMode': 'in', 'Value': list(codes)}
    if mode == 'suffix':
        if type(year) is not int or not _MIN_YEAR <= year <= _MAX_YEAR:
            raise MpnUnsupported('MPN suffix year unsupported')
        return {'PropertyName': 'PeriodCode', 'MatchMode': 'endsWith', 'Value': str(year),
                'CaseSensitive': True, 'AsString': False}
    raise MpnUnsupported('MPN experimental operator unsupported')


def run_period_probe(page, run, folder, *, max_pages, check_cancel=None):
    """Baseline remains COMPLETE; experimental results are isolated and explicit."""
    from coretax_mpn_ui import AccountingUI
    from coretax_browser import _atomic_checkpoint
    if check_cancel:
        check_cancel()
    root = Path(folder) / 'mpn-period-probe'
    report = {'format': 'mpn-period-probe-v1', 'production_scope_changed': False}
    with DirectoryGuard() as guard:
        try:
            guard.include(_mpn_directories(root.parent))
            root.mkdir(exist_ok=False)
            guard.include(_mpn_directories(root))
        except OSError as error:
            if check_cancel:
                check_cancel()
            # Never publish into a directory this probe did not create and pin.
            report.update(status='NOT_PROVEN', failed_phase='output_setup',
                          failure_type=type(error).__name__)
            print('MPN period/page-size experiment:', json.dumps(report, ensure_ascii=False))
            return report
        phase = 'baseline'
        try:
            plan, all_parents, wanted, missing, first_query = baseline(run, folder, check_cancel=check_cancel)
            report.update(catalog_codes=plan['catalog_codes'], year_codes=len(plan['codes']),
                          unclassified_codes=plan['unclassified_codes'], missing_labels=plan['missing_labels'],
                          baseline_uncovered_parents=missing, baseline_parents=len(all_parents),
                          baseline_year_parents=len(wanted))
            def fresh(name, scoped, expected, rule=None):
                if check_cancel:
                    check_cancel()
                directory = root / name
                directory.mkdir(exist_ok=False)
                guard.include(_mpn_directories(directory))
                probe_run = {**run, 'mpn': {'inventory_scope': DEBIT_NONZERO_INVENTORY}}
                with AccountingUI(page, probe_run, directory, check_cancel=check_cancel) as ui:
                    result = scan(ui, expected, plan, directory, scoped=scoped, max_pages=max_pages,
                                  baseline_query=first_query, baseline_pins=run['mpn']['source_pins'],
                                  candidate_rule=rule, check_cancel=check_cancel)
                return {'status': 'MATCH' if result['match'] else 'MISMATCH', **result}

            phase = 'all-years-50'
            report[phase] = fresh(phase, False, all_parents)
            if not report[phase]['match']:
                raise MpnUnsupported('MPN all-years page-size comparison failed')
            if missing:
                report['status'] = 'NOT_PROVEN'
                report['period-or-50'] = {'status': 'BLOCKED_CATALOG_COVERAGE'}
            else:
                parts = baseline_partitions(run, folder, plan, wanted, check_cancel=check_cancel)
                # Test observed nonempty codes plus one empty candidate. This
                # proves the union against this baseline, not all catalog codes.
                tested = [code for code in plan['codes'] if parts[code]]
                empty = next((code for code in plan['codes'] if not parts[code]), None)
                if empty is not None:
                    tested.append(empty)
                phase = 'period-single-equals'
                if check_cancel:
                    check_cancel()
                single_root = root / phase
                single_root.mkdir(exist_ok=False)
                guard.include(_mpn_directories(single_root))
                partitions = []
                remaining_pages, remaining_bytes = 256, 64*1024*1024
                try:
                    probe_run = {**run, 'mpn': {'inventory_scope': DEBIT_NONZERO_INVENTORY}}
                    with AccountingUI(page, probe_run, single_root, check_cancel=check_cancel) as ui:
                        for index, code in enumerate(tested):
                            if check_cancel:
                                check_cancel()
                            if remaining_pages <= 0 or remaining_bytes <= 0:
                                raise MpnUnsupported('MPN experimental partition budget reached')
                            directory = single_root / f'{index+1:03d}'
                            directory.mkdir(exist_ok=False)
                            guard.include(_mpn_directories(directory))
                            # First anchor has its own isolated private receipt.
                            result = scan(ui, parts[code], plan, directory, scoped=True,
                                          max_pages=min(max_pages,remaining_pages), byte_limit=remaining_bytes,
                                          baseline_query=first_query, baseline_pins=run['mpn']['source_pins'],
                                          candidate_rule=period_rule([code]), expected_code=code,
                                          prepared=index>0, check_cancel=check_cancel)
                            partitions.append(result)
                            remaining_pages -= result['pages']
                            remaining_bytes -= result['bytes']
                    ok = bool(partitions) and len(partitions)==len(tested) and all(p['match'] for p in partitions)
                    report[phase] = {'status': 'MATCH' if ok else 'MISMATCH', 'match': ok,
                                     'tested_codes': len(tested), 'catalog_codes': len(plan['codes']),
                                     'expected_parents': len(wanted),
                                     'actual_parents': sum(p['actual_parents'] for p in partitions),
                                     'missing': sum(p['missing'] for p in partitions),
                                     'extra': sum(p['extra'] for p in partitions),
                                     'changed': sum(p['changed'] for p in partitions),
                                     'pages': sum(p['pages'] for p in partitions),
                                     'seconds': round(sum(p['seconds'] for p in partitions),2),
                                     'complete_scan': ok}
                except (MpnUnsupported, PlaywrightError) as error:
                    report[phase] = {'status': 'NOT_PROVEN', 'failure_type': type(error).__name__,
                                     'completed_codes': len(partitions)}
                for name, rule in (
                        ('period-or-50', period_rule(plan['codes'])),
                        ('period-or-reversed-50', alternative_rule('reversed',plan['codes'],run['year'])),
                        ('period-in-50', alternative_rule('in',plan['codes'],run['year'])),
                        ('period-suffix-50', alternative_rule('suffix',plan['codes'],run['year']))):
                    phase = name
                    try:
                        report[name] = fresh(name, True, wanted, rule)
                    except (MpnUnsupported, PlaywrightError) as error:
                        report[name] = {'status': 'NOT_PROVEN','failure_type':type(error).__name__}
                report['status'] = ('MATCH' if any(report.get(name,{}).get('match') for name in
                                    ('period-single-equals','period-or-50','period-or-reversed-50',
                                     'period-in-50','period-suffix-50')) else 'NOT_PROVEN')
        except (MpnUnsupported, MpnSafetyError, PlaywrightError, OSError) as error:
            report.update(status='NOT_PROVEN', failed_phase=phase, failure_type=type(error).__name__)
        if check_cancel:
            check_cancel()
        try:
            _atomic_checkpoint(root / 'summary.json', report)
        except OSError as error:
            report.update(status='NOT_PROVEN', failed_phase='summary', failure_type=type(error).__name__)
    print('MPN period/page-size experiment:', json.dumps(report, ensure_ascii=False))
    return report

def validate_year_scope_proof(proof):
    if (not isinstance(proof, dict) or set(proof) != {'format', 'catalog_sha256', 'parents', 'pages', 'source_pins'}
            or proof['format'] != 'guarded-in-v1'
            or type(proof['catalog_sha256']) is not str
            or not re.fullmatch(r'[0-9a-f]{64}', proof['catalog_sha256'])
            or not isinstance(proof['source_pins'], dict) or not proof['source_pins']
            or type(proof['parents']) is not int or proof['parents'] < 0
            or not isinstance(proof['pages'], list) or not 1 <= len(proof['pages']) <= 1000):
        raise MpnSafetyError('MPN scoped proof declaration is invalid')
    total_bytes = 0
    for index, item in enumerate(proof['pages'], 1):
        if (not isinstance(item, dict) or set(item) != {
                'path', 'sha256', 'bytes', 'request', 'state', 'actual_rows', 'literal_total'}
                or item['path'] != f'{index:06d}.json'
                or type(item['sha256']) is not str or not re.fullmatch(r'[0-9a-f]{64}', item['sha256'])
                or type(item['bytes']) is not int or not 0 < item['bytes'] <= MAX_BODY
                or type(item['actual_rows']) is not int or not 0 <= item['actual_rows'] <= MPN_PROBE_PAGE_SIZE
                or type(item['literal_total']) is not int or item['literal_total'] < 0
                or not isinstance(item['request'], dict)
                or item['state'] not in ('continue', 'rounded', 'terminal', 'empty-probe')):
            raise MpnSafetyError('MPN scoped page declaration is invalid')
        total_bytes += item['bytes']
    if total_bytes > PROBE_BUDGET:
        raise MpnSafetyError('MPN scoped original byte budget exceeded')


def hold_year_scope_proof(run, root, readers, stack, guard, check_cancel=None):
    """Re-prove native scoped inventory from original bytes, not a summary.

    Keep all-year originals and the scoped originals locked until publication.
    The all-years guard protects even null, malformed or unlisted period codes.
    """
    proof = run['mpn']['year_scope_proof']
    validate_year_scope_proof(proof)
    plan, _, wanted, missing, query, catalog_sha = held_scope_inventory(
        run, readers, check_cancel)
    if (missing or proof['catalog_sha256'] != catalog_sha
            or proof['source_pins'] != run['mpn']['source_pins']):
        raise MpnSafetyError('MPN scoped catalog/unknown-period coverage is unproved')
    initial = deepcopy(query)
    initial['Rows'] = MPN_PROBE_PAGE_SIZE
    initial['Filters'].append(alternative_rule('in', plan['codes'], run['year']))
    directory = root / 'mpn' / run['mpn']['attempt'] / 'year-scope'
    guard.include(_mpn_directories(directory))
    for parent, component in ((root/'mpn'/run['mpn']['attempt'], 'year-scope'),):
        if any(child.name.casefold() == component.casefold() and child.name != component
               for child in parent.iterdir()):
            raise MpnSafetyError('MPN scoped directory contains a case alias')
    held, actual = [], {}
    first, previous, mode, rounded, closed = 0, None, None, False, False
    for item in proof['pages']:
        if check_cancel:
            check_cancel()
        if closed or json.dumps(item['request'], sort_keys=True) != json.dumps(
                {**initial, 'First': first}, sort_keys=True):
            raise MpnSafetyError('MPN scoped original query or offset changed')
        name = item['path']
        if any(child.name.casefold() == name.casefold() and child.name != name for child in directory.iterdir()):
            raise MpnSafetyError('MPN scoped original contains a case alias')
        stream = stack.enter_context(locked_file(directory/name))
        raw = stream.read(MAX_BODY+1)
        if len(raw) != item['bytes'] or hashlib.sha256(raw).hexdigest() != item['sha256']:
            raise MpnSafetyError('MPN scoped original bytes changed')
        body = decode_mpn(raw)
        if body.get('IsSuccessful') is not True or not isinstance(body.get('Payload'), dict):
            raise MpnSafetyError('MPN scoped original envelope is unsupported')
        payload = body['Payload']
        rows = payload.get('Data')
        if (not isinstance(rows, list) or len(rows) != item['actual_rows']
                or source_integer(payload.get('TotalRecords')) != item['literal_total']):
            raise MpnSafetyError('MPN scoped original literal metadata changed')
        if rounded:
            validate_terminal_probe(payload, first, MPN_PROBE_PAGE_SIZE, len(actual))
            state = 'empty-probe'
        else:
            mode, previous, state = page_contract(payload, first, MPN_PROBE_PAGE_SIZE, previous, mode)
        if state != item['state']:
            raise MpnSafetyError('MPN scoped original terminal state changed')
        for row in rows:
            if (not isinstance(row, dict) or not _identity(row.get('RecordId'))
                    or row['RecordId'] in actual
                    or row.get('TaxpayerAggregateIdentifier') != run['mpn']['taxpayer_id']
                    or row.get('TaxpayerTIN') != run['npwp'] or row.get('IsCancelled') is not False
                    or not mpn_parent_matches_scope(row, DEBIT_NONZERO_INVENTORY)
                    or period_code_year(row.get('PeriodCode')) != run['year']
                    or row.get('PeriodCode') not in plan['codes']):
                raise MpnSafetyError('MPN scoped original parent identity or period changed')
            actual[row['RecordId']] = _source_digest(row)
        held.append((item,stream))
        if state in ('terminal', 'empty-probe'):
            closed = True
        elif state == 'rounded':
            rounded = True
            first += MPN_PROBE_PAGE_SIZE
        else:
            first += len(rows)
    if not closed or actual != wanted or proof['parents'] != len(actual):
        raise MpnSafetyError('MPN scoped original coverage differs from held all-years inventory')
    return held


def guarded_year_scope(page, run, folder, *, max_pages, check_cancel=None):
    """Production gate: native IN acquisition plus a current all-years witness.

    The all-years capture remains the independent detail/bootstrap/provenance
    source. A failed native query never silently becomes all-years COMPLETE.
    """
    from coretax_mpn_ui import AccountingUI
    value = run['mpn']
    if (not value['inventory_complete'] or not value['details_complete'] or value['audit']
            or value.get('year_scope_mode') != 'guarded-in-v1'):
        raise MpnUnsupported('MPN guarded scope requires complete original all-years coverage')
    baseline_value = {k:v for k,v in value.items() if k not in ('year_scope_mode','year_scope_proof')}
    baseline_run = {**run, 'complete': True, 'mpn': {**baseline_value, 'status': 'COMPLETE'}}
    with mpn_custody(baseline_run, folder, check_cancel=check_cancel) as readers:
        plan, _, wanted, missing, query, catalog_sha = held_scope_inventory(
            baseline_run, readers, check_cancel)
    if check_cancel:
        check_cancel()
    if missing:
        raise MpnUnsupported('MPN guarded scope has unknown or uncatalogued in-scope parents')
    directory = Path(folder)/'mpn'/value['attempt']/'year-scope'
    with DirectoryGuard() as guard:
        guard.include(_mpn_directories(directory.parent))
        directory.mkdir(exist_ok=False)
        guard.include(_mpn_directories(directory))
        probe_run = {**run, 'mpn': {'inventory_scope': DEBIT_NONZERO_INVENTORY}}
        with AccountingUI(page, probe_run, directory, check_cancel=check_cancel) as ui:
            result = scan(ui, wanted, plan, directory, scoped=True, max_pages=max_pages,
                          baseline_query=query, baseline_pins=value['source_pins'],
                          candidate_rule=alternative_rule('in',plan['codes'],run['year']),
                          catalog_sha256=catalog_sha, check_cancel=check_cancel)
        if check_cancel:
            check_cancel()
        if not result['match']:
            raise MpnUnsupported('MPN guarded IN inventory does not match the all-years witness')
        receipt = json.loads((directory/'diagnostic-receipt.json').read_text(encoding='utf-8'))
        proof = {'format': 'guarded-in-v1', 'catalog_sha256': catalog_sha,
                 'source_pins': deepcopy(value['source_pins']),
                 'parents': len(wanted), 'pages': receipt['pages']}
        validate_year_scope_proof(proof)
    return proof


# Scoped-only investigation. These candidates are intentionally not a production
# transport contract: a zero-row response alone cannot certify exclusion.
COVERAGE_REQUEST_BUDGET = 256 * 1024
COVERAGE_CODE_LIMIT = 10000
COVERAGE_RESPONSE_BUDGET = PROBE_BUDGET
COVERAGE_RECEIPT_QUERY_BUDGET = 8 * 1024 * 1024


def coverage_partition(run, readers, check_cancel=None):
    """Build independent expected partitions from the current held originals."""
    plan, all_parents, wanted, missing, query, catalog_sha = held_scope_inventory(run, readers, check_cancel)
    bindings = {b['path']: b for b in run['mpn']['bindings']}
    codes, parents = None, {}
    for item, stream in readers:
        if check_cancel:
            check_cancel()
        kind = bindings[item['path']]['kind']
        if kind not in ('catalog', 'list'):
            continue
        stream.seek(0)
        raw = stream.read(MAX_BODY + 1)
        if kind == 'catalog':
            _, inventory = captured_catalogs(decode_mpn(raw), include_codes=True)
            codes = inventory.get('PERIOD')
            if not codes:
                raise MpnUnsupported('MPN coverage catalog inventory is unavailable')
        elif kind == 'list':
            for row in decode_mpn(raw)['Payload']['Data']:
                parents[row['RecordId']] = row.get('PeriodCode')
    if not codes or set(parents) != set(all_parents):
        raise MpnSafetyError('MPN coverage original partition is incomplete')
    # Do not exclude malformed catalog codes from the unknown-code witness.
    known = sorted(code for code in codes if period_code_year(code) is not None)
    if not known or len(known) > COVERAGE_CODE_LIMIT:
        raise MpnUnsupported('MPN coverage catalog query exceeds supported bound')
    known_set = set(known)
    selected = set(plan['codes'])
    nulls = {key: all_parents[key] for key, code in parents.items() if code is None}
    unknown = {key: all_parents[key] for key, code in parents.items()
               if code is not None and (type(code) is not str or code not in known_set)}
    complement = {key: all_parents[key] for key, code in parents.items()
                  if code is not None and (type(code) is not str or code not in selected)}
    observed = {code for code in parents.values() if type(code) is str and code in known_set}
    # Prefer one actual selected-year code and one actual out-of-year code.
    # Removing them from the exclusion array must return their original rows.
    control = []
    for subset in (observed & selected, observed - selected):
        if subset:
            control.append(min(subset))
    control_set = set(control)
    control_rows = {key: all_parents[key] for key, code in parents.items()
                    if type(code) is str and code in control_set}
    if not control_rows:
        raise MpnUnsupported('MPN complement positive control unavailable')
    return {'plan': plan, 'query': query, 'catalog_sha': catalog_sha,
            'all_count': len(all_parents), 'wanted_count': len(wanted),
            'uncovered': missing, 'known': known, 'control': control,
            'nulls': nulls, 'unknown': unknown, 'complement': complement,
            'control_rows': control_rows}


def coverage_cases(partition):
    """Return exact candidate predicates and independent expected fingerprints."""
    def rule(mode, value):
        return {'PropertyName': 'PeriodCode', 'MatchMode': mode, 'Value': value,
                'CaseSensitive': True, 'AsString': False}

    known = partition['known']
    control = set(partition['control'])
    return (
        ('not-in-year', rule('notIn', partition['plan']['codes']), partition['complement']),
        ('not-in-known-control', rule('notIn', [code for code in known if code not in control]),
         {**partition['unknown'], **partition['control_rows']}),
        ('not-in-known', rule('notIn', known), partition['unknown']),
        ('is-null', rule('isNull', None), partition['nulls']),
    )


def replay_coverage_pages(run, directory, receipt, initial, expected, check_cancel=None, *,
                          hold=None, return_rows=False):
    """Independently hold and reconcile diagnostic-only original pages.

    Unlike production custody, a mismatch is a valid diagnostic outcome.
    Malformed/foreign evidence, query drift or unfinished pagination are not.
    """
    if not isinstance(receipt, dict) or set(receipt) != {'pages'}:
        raise MpnSafetyError('MPN coverage receipt shape changed')
    pages = receipt['pages']
    if not isinstance(pages, list) or not 1 <= len(pages) <= 1000:
        raise MpnSafetyError('MPN coverage page count is invalid')
    actual, periods, retained = {}, {}, []
    first, previous, mode, rounded, closed, total_bytes = 0, None, None, False, False, 0
    with ExitStack() as local:
        if hold is None:
            guard = local.enter_context(DirectoryGuard())
            stack = local
        else:
            guard, stack = hold
        guard.include(_mpn_directories(directory))
        # Check all numbered aliases in one pass, without retaining unrelated names.
        for child in directory.iterdir():
            if check_cancel:
                check_cancel()
            folded = child.name.casefold()
            if (folded != child.name and re.fullmatch(r'[0-9]{6}\.json', folded)
                    and 1 <= int(folded[:6]) <= len(pages)):
                raise MpnSafetyError('MPN coverage evidence contains a case alias')
        for index, item in enumerate(pages, 1):
            if check_cancel:
                check_cancel()
            name = f'{index:06d}.json'
            if (closed or not isinstance(item, dict) or set(item) != {
                    'path', 'sha256', 'bytes', 'request', 'state', 'actual_rows', 'literal_total'}
                    or item['path'] != name
                    or type(item['bytes']) is not int or not 0 < item['bytes'] <= MAX_BODY
                    or type(item['sha256']) is not str or not re.fullmatch(r'[0-9a-f]{64}', item['sha256'])
                    or type(item['actual_rows']) is not int or type(item['literal_total']) is not int
                    or json.dumps(item['request'], sort_keys=True) != json.dumps(
                        {**initial, 'First': first}, sort_keys=True)):
                raise MpnSafetyError('MPN coverage receipt query or position changed')
            stream = stack.enter_context(locked_file(directory / name))
            raw = stream.read(MAX_BODY + 1)
            total_bytes += len(raw)
            if (total_bytes > COVERAGE_RESPONSE_BUDGET or len(raw) != item['bytes']
                    or hashlib.sha256(raw).hexdigest() != item['sha256']):
                raise MpnSafetyError('MPN coverage original bytes changed')
            body = decode_mpn(raw)
            if body.get('IsSuccessful') is not True or not isinstance(body.get('Payload'), dict):
                raise MpnSafetyError('MPN coverage original envelope changed')
            payload = body['Payload']
            rows = payload.get('Data')
            if (not isinstance(rows, list) or len(rows) != item['actual_rows']
                    or source_integer(payload.get('TotalRecords')) != item['literal_total']):
                raise MpnSafetyError('MPN coverage cardinality metadata changed')
            if rounded:
                validate_terminal_probe(payload, first, MPN_PROBE_PAGE_SIZE, len(actual))
                state = 'empty-probe'
            else:
                mode, previous, state = page_contract(payload, first, MPN_PROBE_PAGE_SIZE, previous, mode)
            if item['state'] != state:
                raise MpnSafetyError('MPN coverage original terminal state changed')
            for row in rows:
                if (not isinstance(row, dict) or not _identity(row.get('RecordId'))
                        or row['RecordId'] in actual
                        or row.get('TaxpayerAggregateIdentifier') != run['mpn']['taxpayer_id']
                        or row.get('TaxpayerTIN') != run['npwp'] or row.get('IsCancelled') is not False
                        or not mpn_parent_matches_scope(row, DEBIT_NONZERO_INVENTORY)):
                    raise MpnSafetyError('MPN coverage original row identity changed')
                actual[row['RecordId']] = _source_digest(row)
                periods[row['RecordId']] = row.get('PeriodCode')
            retained.append((item, stream))
            if state in ('terminal', 'empty-probe'):
                closed = True
            elif state == 'rounded':
                rounded = True
                first += MPN_PROBE_PAGE_SIZE
            else:
                first += len(rows)
        if not closed:
            raise MpnSafetyError('MPN coverage original inventory lacks terminal proof')
        if check_cancel:
            check_cancel()
        result = {**compare(expected, actual), 'pages': len(pages), 'bytes': total_bytes}
        return (result, actual, periods, retained) if return_rows else result


def run_coverage_probe(page, run, folder, *, max_pages, check_cancel=None):
    """Test native complement and null operators without enabling scoped-only.

    A fresh current all-years witness is essential while server exclusion and
    null semantics are not established. Keep the ordinary production workbook.
    """
    from coretax_mpn_ui import AccountingUI
    from coretax_browser import _atomic_checkpoint
    if check_cancel:
        check_cancel()
    root = Path(folder) / 'mpn-coverage-probe'
    report = {'format': 'mpn-coverage-probe-v1', 'status': 'NOT_PROVEN',
              'production_scope_changed': False, 'scoped_only_authorized': False}
    with DirectoryGuard() as guard:
        guard.include(_mpn_directories(root.parent))
        if check_cancel:
            check_cancel()
        root.mkdir(exist_ok=False)
        guard.include(_mpn_directories(root))

        def write_summary():
            if check_cancel:
                check_cancel()
            _atomic_checkpoint(root / 'summary.json', report)

        phase = 'baseline'
        try:
            if not run.get('complete') or run['mpn']['status'] != 'COMPLETE':
                raise MpnUnsupported('MPN coverage probe requires complete all-years originals')
            with mpn_custody(run, folder, check_cancel=check_cancel) as readers:
                partition = coverage_partition(run, readers, check_cancel)
            report.update(baseline_parents=partition['all_count'],
                          baseline_year_parents=partition['wanted_count'],
                          baseline_uncovered_parents=partition['uncovered'],
                          valid_catalog_codes=len(partition['known']),
                          unclassified_catalog_codes=partition['plan']['unclassified_codes'],
                          control_codes=len(partition['control']),
                          control_parents=len(partition['control_rows']),
                          unknown_nonnull_parents=len(partition['unknown']),
                          unknown_positive_observed=bool(partition['unknown']),
                          null_parents=len(partition['nulls']),
                          null_positive_observed=bool(partition['nulls']))
            write_summary()
            remaining = COVERAGE_RESPONSE_BUDGET
            for name, rule, expected in coverage_cases(partition):
                if check_cancel:
                    check_cancel()
                phase = name
                directory = root / name
                directory.mkdir(exist_ok=False)
                guard.include(_mpn_directories(directory))
                initial = deepcopy(partition['query'])
                initial['Rows'] = MPN_PROBE_PAGE_SIZE
                initial['Filters'].append(deepcopy(rule))
                query_bytes = len(json.dumps(initial, ensure_ascii=False,
                                             separators=(',', ':')).encode('utf-8'))
                try:
                    if remaining <= 0 or query_bytes > COVERAGE_REQUEST_BUDGET:
                        raise MpnUnsupported('MPN coverage query/response budget reached')
                    probe_run = {**run, 'mpn': {'inventory_scope': DEBIT_NONZERO_INVENTORY}}
                    with AccountingUI(page, probe_run, directory, check_cancel=check_cancel) as ui:
                        result = scan(ui, expected, partition['plan'], directory, scoped=False,
                                      max_pages=min(max_pages,1000,COVERAGE_RECEIPT_QUERY_BUDGET//query_bytes),
                                      baseline_query=partition['query'],
                                      baseline_pins=run['mpn']['source_pins'], candidate_rule=rule,
                                      catalog_sha256=partition['catalog_sha'],
                                      byte_limit=remaining, request_byte_limit=COVERAGE_REQUEST_BUDGET,
                                      check_cancel=check_cancel)
                    if check_cancel:
                        check_cancel()
                    receipt = json.loads((directory/'diagnostic-receipt.json').read_text(encoding='utf-8'))
                    held = replay_coverage_pages(run, directory, receipt, initial, expected, check_cancel)
                    if any(result[key] != value for key, value in held.items()):
                        raise MpnSafetyError('MPN coverage replay differs from live comparison')
                    report[name] = {'status': 'MATCH' if held['match'] else 'MISMATCH',
                                    **held, 'seconds': result['seconds'], 'query_bytes': query_bytes,
                                    'held_replay': True}
                except (MpnUnsupported, PlaywrightError) as error:
                    report[name] = {'status': 'NOT_PROVEN', 'failure_type': type(error).__name__,
                                    'query_bytes': query_bytes}
                # Account for safely retained originals even when the scan was refused.
                remaining -= sum(path.stat().st_size for path in directory.glob('[0-9]*.json'))
                write_summary()
            names = [name for name, _, _ in coverage_cases(partition)]
            report['status'] = ('MATCH' if all(report.get(name, {}).get('status') == 'MATCH'
                                               for name in names) else 'NOT_PROVEN')
            # Even MATCH only proves this observed inventory. Null-positive
            # evidence is mandatory before considering a production contract.
            report['null_positive_observed'] = bool(partition['nulls'])
            report['remaining_contracts'] = ['production_complement_and_null_semantics_review',
                                             'scoped_only_detail_bootstrap_and_held_custody']
            if not partition['nulls']:
                report['remaining_contracts'].append('null_positive_live_evidence')
            if not partition['unknown']:
                report['remaining_contracts'].append('unknown_code_positive_live_evidence')
        except (MpnUnsupported, MpnSafetyError, PlaywrightError, OSError) as error:
            report.update(status='NOT_PROVEN', failed_phase=phase, failure_type=type(error).__name__)
        write_summary()
    print('MPN scoped-only coverage investigation:', json.dumps(report, ensure_ascii=False))
    return report


# Native scoped-only is explicitly opt-in while positive live null/malformed
# examples remain unavailable. It never falls back after a failed guard.
SCOPED_ONLY_FORMAT = 'scoped-only-in-v2'
SCOPED_ONLY_DIRECT_FORMAT = 'scoped-only-in-v3'
SCOPED_GUARDS = ('not-in-known-control', 'not-in-known', 'is-null')


def scoped_bootstrap_context(run, request, raw, catalog_raw, *, proof_format=SCOPED_ONLY_FORMAT):
    """Derive all predicates from an owned first-page witness and catalog."""
    if (not isinstance(request, dict) or request.get('First') != 0
            or type(request.get('First')) is not int or request.get('Rows') != MPN_PROBE_PAGE_SIZE
            or type(request.get('Rows')) is not int
            or request.get('TaxpayerAggregateIdentifier') != run['mpn']['taxpayer_id']
            or not mpn_parent_filters_match(request, inventory_scope=DEBIT_NONZERO_INVENTORY)):
        raise MpnSafetyError('MPN scoped-only bootstrap query is unproved')
    if (set(request) != {'TaxpayerAggregateIdentifier','First','Rows','SortField',
                         'SortOrder','LanguageId','Filters'}
            or request['SortField'] != 'PostingDate' or type(request['SortOrder']) is not int
            or request['SortOrder'] != -1 or request['LanguageId'] not in ('en-US','id-ID')):
        raise MpnSafetyError('MPN scoped-only bootstrap shape changed')
    if proof_format == SCOPED_ONLY_DIRECT_FORMAT and not mpn_scoped_bootstrap_matches(
            request, run['mpn']['taxpayer_id'], run['mpn']['source_pins']):
        raise MpnSafetyError('MPN scoped-only direct bootstrap query or provider changed')
    body = decode_mpn(raw)
    if body.get('IsSuccessful') is not True or not isinstance(body.get('Payload'), dict):
        raise MpnUnsupported('MPN scoped-only bootstrap envelope is unsupported')
    payload = body['Payload']
    page_contract(payload, 0, MPN_PROBE_PAGE_SIZE, None, None)
    plan = period_plan(catalog_raw,run['year'])
    _, inventories = captured_catalogs(decode_mpn(catalog_raw),include_codes=True)
    known = sorted(code for code in inventories.get('PERIOD', ()) if period_code_year(code) is not None)
    if not known or len(known)>COVERAGE_CODE_LIMIT:
        raise MpnUnsupported('MPN scoped-only catalog exceeds supported bound')
    if plan['missing_labels']:
        raise MpnUnsupported('MPN scoped-only year catalog labels are ambiguous')
    known_set, selected = set(known), set(plan['codes'])
    parents, year_rows = {}, []
    for row in payload['Data']:
        if (not isinstance(row,dict) or not _identity(row.get('RecordId'))
                or row['RecordId'] in parents
                or row.get('TaxpayerAggregateIdentifier') != run['mpn']['taxpayer_id']
                or row.get('TaxpayerTIN') != run['npwp'] or row.get('IsCancelled') is not False
                or not mpn_parent_matches_scope(row,DEBIT_NONZERO_INVENTORY)):
            raise MpnSafetyError('MPN scoped-only bootstrap parent identity changed')
        code = row.get('PeriodCode')
        if type(code) is not str or code not in known_set:
            raise MpnUnsupported('MPN scoped-only bootstrap includes unknown period')
        parents[row['RecordId']] = (code,_source_digest(row))
        if code in selected:
            year_rows.append(row)
    observed = {code for code,_ in parents.values()}
    controls = [min(subset) for subset in (observed & selected,observed - selected) if subset]
    if not controls:
        raise MpnUnsupported('MPN scoped-only positive control unavailable')
    if proof_format in (SCOPED_ONLY_FORMAT, SCOPED_ONLY_DIRECT_FORMAT):
        # The inverse query witnesses every selected-year row, even when
        # the ordinary first page contains only other years.
        controls = sorted(selected.union(controls))
    control_rows = {key:digest for key,(code,digest) in parents.items() if code in controls}
    def rule(mode,value):
        return {'PropertyName':'PeriodCode','MatchMode':mode,'Value':value,
                'CaseSensitive':True,'AsString':False}
    rules = {
        'not-in-known-control':rule('notIn',[code for code in known if code not in controls]),
        'not-in-known':rule('notIn',known),
        'is-null':rule('isNull',None),
    }
    initial = {**deepcopy(request),'First':0}
    initial['Filters'].append(alternative_rule('in',plan['codes'],run['year']))
    return {'plan':plan,'query':deepcopy(request),'initial':initial,
            'catalog_sha256':hashlib.sha256(catalog_raw).hexdigest(),
            'controls':controls,'control_rows':control_rows,'rules':rules,
            'year_rows':year_rows,
            'allow_list_first_detail':(proof_format == SCOPED_ONLY_DIRECT_FORMAT
                                       or proof_format == SCOPED_ONLY_FORMAT and not year_rows),
            'year_fingerprints':{row['RecordId']:_source_digest(row) for row in year_rows}}


def validate_scoped_guard(name,context,actual,periods):
    if name == 'not-in-known-control':
        if (not context['control_rows'] or any(actual.get(key)!=digest
                for key,digest in context['control_rows'].items())
                or any(type(code) is not str or code not in context['controls']
                       for code in periods.values())):
            raise MpnUnsupported('MPN scoped-only positive control or unknown period coverage failed')
    elif name in ('not-in-known','is-null'):
        if actual:
            raise MpnUnsupported('MPN scoped-only unknown or null period inventory is nonempty')
    else:
        raise MpnSafetyError('MPN scoped-only unexpected guard')


def scoped_guard_query(context,name):
    query=deepcopy(context['query'])
    query['Filters'].append(deepcopy(context['rules'][name]))
    if len(json.dumps(query,ensure_ascii=False,separators=(',',':')).encode('utf-8')) > COVERAGE_REQUEST_BUDGET:
        raise MpnUnsupported('MPN scoped-only guard query exceeds byte budget')
    return query


def prepare_scoped_only(ui,private,max_pages,guard):
    """Establish exclusion guards from the first unfiltered page only."""
    ui._stop()
    ui._freeze_catalog()
    if ui.reference_raw is None:
        ui._acquire_reference(ui.list_snapshot)
    ui._stop()
    bootstrap = ui.list_snapshot
    origin = bootstrap.get('origin')
    if (bootstrap.get('diagnostic_only') or bootstrap.get('preparation_only')
            or origin not in (None, SCOPED_BOOTSTRAP_ORIGIN)):
        raise MpnSafetyError('MPN scoped-only requires an owned list bootstrap')
    proof_format = SCOPED_ONLY_DIRECT_FORMAT if origin == SCOPED_BOOTSTRAP_ORIGIN else SCOPED_ONLY_FORMAT
    context = scoped_bootstrap_context(ui.run, bootstrap['request'], bootstrap['raw'], ui.reference_raw,
                                       proof_format=proof_format)
    ui._stop()
    directory=private/'scoped-only'
    directory.mkdir(exist_ok=False)
    guard.include(_mpn_directories(directory))
    ui._stop()
    with (directory/'bootstrap.json').open('xb') as stream:
        stream.write(bootstrap['raw'])
        stream.flush()
        os.fsync(stream.fileno())
    proof={'format':proof_format,'catalog_sha256':context['catalog_sha256'],
           'source_pins':deepcopy(ui.pins),
           'bootstrap':{'path':'bootstrap.json','sha256':hashlib.sha256(bootstrap['raw']).hexdigest(),
                        'bytes':len(bootstrap['raw']),'request':deepcopy(bootstrap['request'])},
           'guards':{}}
    if origin == SCOPED_BOOTSTRAP_ORIGIN:
        proof['bootstrap']['origin'] = origin
    # Preserve the real first detail source, including the verified DOM
    # projection if available. It is consumed exactly once on the IN page.
    prefetched=None
    if context['year_rows'] and not context['allow_list_first_detail']:
        parent=context['year_rows'][0]
        prefetched=[]
        detail_bytes=0
        for detail,dom in ui.detail_pages(parent,max_pages):
            ui._stop()
            detail_bytes+=len(detail['raw'])
            if detail_bytes>PROBE_BUDGET:
                raise MpnUnsupported('MPN scoped-only observed detail bootstrap exceeds byte budget')
            prefetched.append((detail,dom))
        if not prefetched or getattr(ui,'_direct_detail_query',None) is None:
            raise MpnUnsupported('MPN scoped-only observed detail bootstrap incomplete')
    remaining = COVERAGE_RESPONSE_BUDGET
    for name in SCOPED_GUARDS:
        ui._stop()
        if remaining <= 0:
            raise MpnUnsupported('MPN scoped-only guard byte budget reached')
        path=directory/name
        path.mkdir(exist_ok=False)
        guard.include(_mpn_directories(path))
        query=scoped_guard_query(context,name)
        query_bytes=len(json.dumps(query,separators=(',',':')).encode('utf-8'))
        result = scan(ui, {}, context['plan'], path, scoped=False,
                      max_pages=min(max_pages, 1000, COVERAGE_RECEIPT_QUERY_BUDGET // query_bytes),
                      baseline_query=context['query'], baseline_pins=proof['source_pins'],
                      candidate_rule=context['rules'][name], catalog_sha256=context['catalog_sha256'],
                      byte_limit=remaining, request_byte_limit=COVERAGE_REQUEST_BUDGET,
                      owned_bootstrap=True, check_cancel=ui.check_cancel)
        ui._stop()
        receipt=json.loads((path/'diagnostic-receipt.json').read_text(encoding='utf-8'))
        replay, actual, periods, _ = replay_coverage_pages(
            ui.run, path, receipt, query, {}, ui.check_cancel, return_rows=True)
        if replay['bytes'] != result['bytes']:
            raise MpnSafetyError('MPN scoped-only guard byte count differs from live scan')
        remaining -= replay['bytes']
        validate_scoped_guard(name,context,actual,periods)
        if name=='not-in-known-control':
            context['selected_control']={key:actual[key] for key,code in periods.items()
                                         if code in context['plan']['codes']}
        proof['guards'][name]=receipt['pages']
    validate_scoped_only_proof(proof)
    ui._stop()
    ui.scoped_inventory_query=deepcopy(context['initial'])
    return context,proof,prefetched


def scoped_inventory_pages(ui,context,max_pages):
    """Admit native IN originals, never diagnostic snapshots."""
    first,previous,mode,rounded,closed=0,None,None,False,False
    actual, actual_controls={}, {}
    selected=set(context['plan']['codes'])
    selected_controls=selected & set(context['controls'])
    anchor=context['year_rows'][0]['RecordId'] if context['year_rows'] else None
    for _ in range(max_pages):
        ui._stop()
        query={**context['initial'],'First':first}
        snapshot=ui._direct_page('list',query,ui.list_snapshot,scoped_inventory=True)
        ui._stop()
        if (snapshot.get('origin')!=SCOPED_POST_ORIGIN or snapshot.get('diagnostic_only')
                or snapshot['request']!=query or snapshot['first']!=first
                or snapshot['page_size'] != MPN_PROBE_PAGE_SIZE
                or not mpn_scoped_filters_match(query,context['plan']['codes'])):
            raise MpnSafetyError('MPN scoped-only inventory binding changed')
        body=decode_mpn(snapshot['raw'])
        if body.get('IsSuccessful') is not True:
            raise MpnUnsupported('MPN scoped-only inventory response failed')
        payload=body['Payload']
        rows=payload['Data']
        if rounded:
            validate_terminal_probe(payload, first, MPN_PROBE_PAGE_SIZE, len(actual))
            state='empty-probe'
        else:
            mode, previous, state = page_contract(payload, first, MPN_PROBE_PAGE_SIZE, previous, mode)
        for row in rows:
            identifier=row.get('RecordId')
            if (not _identity(identifier) or identifier in actual
                    or row.get('TaxpayerAggregateIdentifier')!=ui.taxpayer
                    or row.get('TaxpayerTIN')!=ui.run['npwp'] or row.get('IsCancelled') is not False
                    or not mpn_parent_matches_scope(row,DEBIT_NONZERO_INVENTORY)
                    or type(row.get('PeriodCode')) is not str or row['PeriodCode'] not in selected):
                raise MpnSafetyError('MPN scoped-only parent identity or period changed')
            digest=_source_digest(row)
            if identifier in context['year_fingerprints'] and context['year_fingerprints'][identifier]!=digest:
                raise MpnSafetyError('MPN scoped-only observed parent changed')
            if not actual and identifier != anchor and not context['allow_list_first_detail']:
                raise MpnUnsupported('MPN scoped-only first detail bootstrap unavailable')
            actual[identifier]=digest
            if row['PeriodCode'] in selected_controls:
                actual_controls[identifier]=digest
        if state=='rounded':
            snapshot['terminal_role']='rounded-tail-v1'
        elif state=='empty-probe':
            snapshot['terminal_role']='empty-probe-v1'
        snapshot['total_mode']=mode
        ui.list_snapshot=snapshot
        yield snapshot
        if ui.observer.latest.get('list') is not snapshot:
            raise MpnSafetyError('MPN scoped-only list changed during detail capture')
        if state in ('terminal','empty-probe'):
            closed=True
            break
        if state=='rounded':
            rounded=True
            first += MPN_PROBE_PAGE_SIZE
        else:
            first+=len(rows)
    if (not closed or actual_controls!=context['selected_control']
            or any(actual.get(key)!=digest for key,digest in context['year_fingerprints'].items())):
        raise MpnUnsupported('MPN scoped-only inventory or observed coverage incomplete')


def validate_scoped_only_proof(proof):
    if (not isinstance(proof,dict) or set(proof)!={'format','catalog_sha256','source_pins','bootstrap','guards'}
            or proof['format'] not in (LEGACY_SCOPED_ONLY_FORMAT, SCOPED_ONLY_FORMAT, SCOPED_ONLY_DIRECT_FORMAT)
            or type(proof['catalog_sha256']) is not str
            or not re.fullmatch(r'[0-9a-f]{64}',proof['catalog_sha256'])
            or not isinstance(proof['source_pins'],dict) or not proof['source_pins']
            or not isinstance(proof['guards'],dict) or set(proof['guards'])!=set(SCOPED_GUARDS)):
        raise MpnSafetyError('MPN scoped-only proof declaration invalid')
    item=proof['bootstrap']
    fields = {'path', 'sha256', 'bytes', 'request'}
    if proof['format'] == SCOPED_ONLY_DIRECT_FORMAT:
        fields.add('origin')
    if (not isinstance(item,dict) or set(item) != fields
            or item['path']!='bootstrap.json' or type(item['sha256']) is not str
            or not re.fullmatch(r'[0-9a-f]{64}',item['sha256'])
            or type(item['bytes']) is not int or not 0<item['bytes']<=MAX_BODY
            or not isinstance(item['request'],dict)):
        raise MpnSafetyError('MPN scoped-only bootstrap declaration invalid')
    if proof['format'] == SCOPED_ONLY_DIRECT_FORMAT and (
            item['origin'] != SCOPED_BOOTSTRAP_ORIGIN
            or not _identity(item['request'].get('TaxpayerAggregateIdentifier'))
            or not mpn_scoped_bootstrap_matches(item['request'], item['request']['TaxpayerAggregateIdentifier'],
                                                proof['source_pins'])):
        raise MpnSafetyError('MPN scoped-only direct bootstrap declaration invalid')
    total=0
    for pages in proof['guards'].values():
        if not isinstance(pages,list) or not 1<=len(pages)<=1000:
            raise MpnSafetyError('MPN scoped-only guard page declaration invalid')
        for page in pages:
            if (not isinstance(page,dict) or type(page.get('bytes')) is not int
                    or not 0<page['bytes']<=MAX_BODY):
                raise MpnSafetyError('MPN scoped-only guard byte declaration invalid')
            total+=page['bytes']
    if total>COVERAGE_RESPONSE_BUDGET:
        raise MpnSafetyError('MPN scoped-only guard budget exceeded')


def hold_scoped_only_proof(run,root,readers,stack,guard,check_cancel=None):
    if check_cancel:
        check_cancel()
    proof=run['mpn']['year_scope_proof']
    validate_scoped_only_proof(proof)
    catalog=None
    bindings={b['path']:b for b in run['mpn']['bindings']}
    for item,stream in readers:
        if check_cancel:
            check_cancel()
        if bindings[item['path']]['kind']=='catalog':
            if catalog is not None:
                raise MpnSafetyError('MPN scoped-only catalog duplicated')
            stream.seek(0)
            catalog=stream.read(MAX_BODY+1)
    if (catalog is None or hashlib.sha256(catalog).hexdigest()!=proof['catalog_sha256']
            or proof['source_pins']!=run['mpn']['source_pins']):
        raise MpnSafetyError('MPN scoped-only catalog or provider changed')
    directory=root/'mpn'/run['mpn']['attempt']/'scoped-only'
    guard.include(_mpn_directories(directory))
    if any(p.name.casefold()=='scoped-only' and p.name!='scoped-only' for p in directory.parent.iterdir()):
        raise MpnSafetyError('MPN scoped-only directory contains a case alias')
    item=proof['bootstrap']
    if any(p.name.casefold()==item['path'] and p.name!=item['path'] for p in directory.iterdir()):
        raise MpnSafetyError('MPN scoped-only bootstrap contains a case alias')
    if check_cancel:
        check_cancel()
    stream=stack.enter_context(locked_file(directory/item['path']))
    raw=stream.read(MAX_BODY+1)
    if len(raw)!=item['bytes'] or hashlib.sha256(raw).hexdigest()!=item['sha256']:
        raise MpnSafetyError('MPN scoped-only bootstrap bytes changed')
    context=scoped_bootstrap_context(run,item['request'],raw,catalog,proof_format=proof['format'])
    held=[(item,stream)]
    for name in SCOPED_GUARDS:
        if check_cancel:
            check_cancel()
        if any(p.name.casefold()==name and p.name!=name for p in directory.iterdir()):
            raise MpnSafetyError('MPN scoped-only guard directory contains a case alias')
        _,actual,periods,retained=replay_coverage_pages(
            run,directory/name,{'pages':proof['guards'][name]},scoped_guard_query(context,name),{},
            check_cancel,hold=(guard,stack),return_rows=True)
        validate_scoped_guard(name,context,actual,periods)
        if name=='not-in-known-control':
            context['selected_control']={key:actual[key] for key,code in periods.items()
                                         if code in context['plan']['codes']}
        held.extend(retained)
    return context,held
