"""Offline, copy-only migration of duplicate taxpayer-year output roots.

Historical run directories are indivisible units. Their relative workbook
links and original evidence remain intact. Never delete or rename originals.
"""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
from uuid import uuid4

from coretax_exporter import validate_scope
from spt_desktop import output
from spt_desktop.output_windows import DirectoryGuard, locked_file, move_no_replace

_SCHEMA = 1
_LIMIT = 64 * 1024 * 1024
_MAX_ENTRIES = 100000


class MigrationRefused(ValueError):
    """Fixed categories only; safe to print without private paths."""


def _require(condition, code):
    if not condition:
        raise MigrationRefused(code)


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii')


def _digest(value):
    return hashlib.sha256(_json(value)).hexdigest()


def _component(name):
    _require(isinstance(name, str) and name not in ('', '.', '..')
             and name.rstrip(' .') == name
             and not re.search(r'[<>:"/\\|?*\x00-\x1f\x7f]', name), 'unsafe_component')
    output.reject_windows_device_component(name)


def _plain(path):
    path = output._safe_path(path)
    info = path.lstat()
    _require(stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode), 'unsupported_file_type')
    return info


def _file_digest(path):
    with locked_file(path) as stream:
        size = os.fstat(stream.fileno()).st_size
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    return [size, digest]


def _inventory(root, guard, check_cancel):
    """Exact relative directory/file inventory, including empty directories."""
    root = output._safe_path(root)
    if not root.exists():
        return None
    entries = {}
    pending = [(root, '.')]
    while pending:
        check_cancel()
        path, relative = pending.pop()
        _require(len(entries) < _MAX_ENTRIES, 'inventory_limit')
        info = _plain(path)
        if stat.S_ISDIR(info.st_mode):
            guard.include(output._directories(path))
            entries[relative] = ['directory']
            children = sorted(path.iterdir(), key=lambda child: child.name.casefold())
            seen = set()
            for child in children:
                _component(child.name)
                folded = child.name.casefold()
                _require(folded not in seen, 'case_collision')
                seen.add(folded)
                name = child.name if relative == '.' else relative + '/' + child.name
                pending.append((child, name))
        else:
            entries[relative] = ['file', *_file_digest(path)]
    return entries


def _units(tree):
    """Group each immediate child and all descendants into one no-clobber unit."""
    if tree is None:
        return {}
    _require(tree.get('.') == ['directory'], 'invalid_year_directory')
    units = {}
    for relative, identity in tree.items():
        if relative == '.':
            continue
        head, _, rest = relative.partition('/')
        _require(not head.casefold().startswith('.spt-'), 'unfinished_publication')
        units.setdefault(head, {})[rest or '.'] = identity
    return units


def _scope(downloads, npwp, year, basis, target_name):
    npwp, year = validate_scope(npwp, year)
    _require(basis in ('period', 'submission'), 'invalid_year_basis')
    _component(target_name)
    roots = output.taxpayer_directories(downloads, npwp)
    target = downloads / target_name
    _require(target in roots, 'target_not_existing_npwp_root')
    authorities = [root for root in roots if output._authoritative_root(root, npwp)]
    _require(authorities == [target], 'ambiguous_authoritative_root')
    for root in roots:
        # A contradictory historical receipt is fatal, not an ignored alias.
        output._matching_scope_receipt(root / str(year),
                                      {'npwp': npwp, 'year': year, 'year_basis': basis})
    return roots, target / str(year)


def plan(downloads, npwp, year, basis, target_name, check_cancel=lambda: None):
    """Pure read-only dry run; conflicts never produce an applicable plan."""
    downloads = output._safe_path(downloads)
    npwp, year = validate_scope(npwp, year)
    with DirectoryGuard() as guard:
        guard.include(output._directories(downloads))
        roots, target = _scope(downloads, npwp, year, basis, target_name)
        target_units = _units(_inventory(target, guard, check_cancel))
        sources = {}
        additions = {}
        seen = {name.casefold(): name for name in target_units}
        for root in roots:
            if root == target.parent:
                continue
            tree = _inventory(root / str(year), guard, check_cancel)
            if tree is None:
                continue
            sources[root.name] = tree
            for name, contents in _units(tree).items():
                previous = seen.get(name.casefold())
                if previous is not None:
                    _require(previous == name, 'case_collision')
                    other = target_units.get(name, additions.get(name, {}).get('inventory'))
                    _require(other == contents, 'content_conflict')
                else:
                    seen[name.casefold()] = name
                    additions[name] = {'source': root.name, 'inventory': contents}
        _require(bool(sources), 'no_duplicate_year')
        body = {'schema': _SCHEMA, 'downloads': str(downloads), 'npwp': npwp,
                'year': year, 'basis': basis, 'target': target_name,
                'sources': sources, 'baseline': target_units, 'additions': additions}
        _require(len(_json(body)) <= _LIMIT, 'plan_limit')
        return {'plan': body, 'sha256': _digest(body)}


def _write_plan(path, receipt):
    path = output._safe_path(path)
    # The receipt is immutable and stays outside Downloads and private jobs.
    with path.open('xb') as stream:
        stream.write(_json(receipt))
        stream.flush()
        os.fsync(stream.fileno())


def read_plan(path):
    path = output._safe_path(path)
    with locked_file(path) as stream:
        raw = stream.read(_LIMIT + 1)
    _require(len(raw) <= _LIMIT, 'plan_limit')
    receipt = json.loads(raw)
    _require(isinstance(receipt, dict) and set(receipt) == {'plan', 'sha256'}
             and isinstance(receipt['plan'], dict) and _digest(receipt['plan']) == receipt['sha256'],
             'plan_integrity')
    return receipt


def _copy_unit(source, staged, inventory, guard, check_cancel):
    """Copy into a new staging unit; read back every byte before installation."""
    for relative, identity in sorted(inventory.items(), key=lambda item: (0 if item[0] == '.' else item[0].count('/') + 1, item[0])):
        check_cancel()
        src = source if relative == '.' else source.joinpath(*relative.split('/'))
        dst = staged if relative == '.' else staged.joinpath(*relative.split('/'))
        _plain(src)
        if identity == ['directory']:
            dst.mkdir(exist_ok=False)
            guard.include(output._directories(dst))
        else:
            with locked_file(src) as inp, dst.open('xb') as out:
                shutil.copyfileobj(inp, out, 1024 * 1024)
                out.flush()
                os.fsync(out.fileno())
            _require(['file', *_file_digest(dst)] == identity, 'copy_checksum')
    _require(_inventory(staged, guard, check_cancel) == inventory, 'staging_readback')


def apply(receipt, receipt_path, *, check_cancel=lambda: None):
    """Explicitly install verified copies. Repeating this operation recovers.

    The immutable receipt is the recovery journal: the target may contain
    only baseline units and exact copies named in additions. A crash after
    a move is recognized by content, not an optimistic progress flag.
    """
    _require(sys.platform == 'win32', 'windows_activation_required')
    _require(receipt == read_plan(receipt_path), 'plan_integrity')
    body = receipt['plan']
    _require(set(body) == {'schema', 'downloads', 'npwp', 'year', 'basis', 'target',
                          'sources', 'baseline', 'additions'}
             and type(body.get('schema')) is int and body['schema'] == _SCHEMA
             and isinstance(body.get('sources'), dict)
             and isinstance(body.get('baseline'), dict)
             and isinstance(body.get('additions'), dict)
             and isinstance(body.get('downloads'), str), 'plan_schema')
    downloads = output._safe_path(body['downloads'])
    receipt_path = output._safe_path(receipt_path)
    _require(not receipt_path.is_relative_to(downloads)
             and 'jobs' not in receipt_path.parts, 'private_receipt_location')
    # Reconstruct from live source trees, not untrusted manifest paths.
    with DirectoryGuard() as guard:
        guard.include(output._directories(downloads))
        roots, target = _scope(downloads, body['npwp'], body['year'], body['basis'], body['target'])
        actual = _units(_inventory(target, guard, check_cancel))
        expected = body['baseline']
        _require(all(actual.get(name) == contents for name, contents in expected.items()),
                 'destination_changed')
        sources = {}
        for root in roots:
            if root != target.parent:
                tree = _inventory(root / str(body['year']), guard, check_cancel)
                if tree is not None:
                    sources[root.name] = tree
        _require(sources == body['sources'], 'source_changed')
        # Derive additions from source/baseline again; never trust paths from JSON.
        additions = {}
        seen = {name.casefold(): name for name in expected}
        for root_name, tree in sources.items():
            for name, inventory in _units(tree).items():
                previous = seen.get(name.casefold())
                if previous is not None:
                    _require(previous == name, 'case_collision')
                    _require(expected.get(name, additions.get(name, {}).get('inventory')) == inventory,
                             'content_conflict')
                else:
                    seen[name.casefold()] = name
                    additions[name] = {'source': root_name, 'inventory': inventory}
        _require(additions == body['additions'], 'plan_integrity')
        _require(all(name in expected or (name in additions and unit == additions[name]['inventory'])
                     for name, unit in actual.items()), 'destination_changed')
        if all(name in actual for name in additions):
            return len(additions)
        guard.include(output._directories(target.parent))
        if not target.exists():
            check_cancel()
            target.mkdir(exist_ok=False)
        guard.include(output._directories(target))
        # Unique owned stage stays on the destination volume. An interrupted
        # staging tree is retained, never recursively deleted by recovery.
        staging = downloads / ('.spt-historical-' + uuid4().hex)
        staging.mkdir(exist_ok=False)
        guard.include(output._directories(staging))
        for name in sorted(additions, key=lambda name: (name.casefold() == 'resume.xlsx', name)):
            entry = additions[name]
            check_cancel()
            if name in actual:
                continue
            source = downloads / entry['source'] / str(body['year']) / name
            staged = staging / name
            destination = target / name
            _copy_unit(source, staged, entry['inventory'], guard, check_cancel)
            _require(_inventory(source, guard, check_cancel) == entry['inventory'], 'source_changed')
            _require(_units(_inventory(target, guard, check_cancel)) == actual, 'destination_changed')
            check_cancel()
            # Retain original source readers during the final check.
            with ExitStack() as held:
                for relative, identity in entry['inventory'].items():
                    if identity[0] == 'file':
                        src = source if relative == '.' else source.joinpath(*relative.split('/'))
                        held.enter_context(locked_file(src))
                _require(_inventory(source, guard, check_cancel) == entry['inventory'], 'source_changed')
                _require(_inventory(staged, guard, check_cancel) == entry['inventory'], 'staging_readback')
                for relative, identity in sorted(entry['inventory'].items(),
                                                 key=lambda item: 0 if item[0] == '.' else item[0].count('/') + 1, reverse=True):
                    if identity[0] == 'directory':
                        guard.release(staged if relative == '.' else staged.joinpath(*relative.split('/')))
                move_no_replace(staged, destination)
                _require(_inventory(destination, guard, check_cancel) == entry['inventory'],
                         'destination_readback')
            actual[name] = entry['inventory']
        _require(_units(_inventory(target, guard, check_cancel)) == actual, 'destination_changed')
        for root_name, original in sources.items():
            _require(_inventory(downloads / root_name / str(body['year']), guard, check_cancel)
                     == original, 'source_changed')
        # Empty staging folder only; no recursive deletion.
        guard.release(staging)
        staging.rmdir()
        return len(additions)


def _summary(receipt):
    body = receipt['plan']
    entries = [identity for unit in body['additions'].values()
               for identity in unit['inventory'].values() if identity[0] == 'file']
    return {'sha256': receipt['sha256'], 'source_roots': len(body['sources']),
            'units_to_copy': len(body['additions']), 'files_to_copy': len(entries),
            'bytes_to_copy': sum(identity[1] for identity in entries),
            'originals_retained': True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    dry = commands.add_parser('dry-run', help='read only; optionally write a private receipt')
    dry.add_argument('--downloads', type=Path, required=True)
    dry.add_argument('--npwp', required=True)
    dry.add_argument('--year', type=int, required=True)
    dry.add_argument('--basis', choices=('period', 'submission'), default='period')
    dry.add_argument('--target-name', required=True, help='existing verified NPWP - Nama WP root')
    dry.add_argument('--receipt', type=Path)
    for action in ('apply', 'recover'):
        command = commands.add_parser(action, help='copy only; stop desktop and CLI jobs first')
        command.add_argument('--receipt', type=Path, required=True)
        command.add_argument('--approve-sha256', required=True)
    args = parser.parse_args()
    try:
        if args.action == 'dry-run':
            receipt = plan(args.downloads, args.npwp, args.year, args.basis, args.target_name)
            if args.receipt:
                location = output._safe_path(args.receipt)
                _require(not location.is_relative_to(output._safe_path(args.downloads))
                         and 'jobs' not in location.parts, 'private_receipt_location')
                _write_plan(location, receipt)
            print(json.dumps(_summary(receipt), sort_keys=True), flush=True)
        else:
            receipt = read_plan(args.receipt)
            _require(args.approve_sha256 == receipt['sha256'], 'approval_mismatch')
            apply(receipt, args.receipt)
            print('VERIFIED COPY COMPLETE; ORIGINALS RETAINED', flush=True)
        return 0
    except MigrationRefused as error:
        print('REFUSED', str(error), flush=True)
        return 2
    except KeyboardInterrupt:
        print('INTERRUPTED; ORIGINALS RETAINED; USE SAME RECEIPT TO RECOVER', flush=True)
        return 130
    except Exception as error:
        print('REFUSED', type(error).__name__, flush=True)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
