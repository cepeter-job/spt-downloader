"""Publish verified workbooks with explicit consent and private recovery copies."""
from contextlib import contextmanager, ExitStack
from dataclasses import dataclass
from spt_desktop import diagnostics
import hashlib
from itertools import islice
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import uuid

import coretax
from coretax_exporter import (NO_SECTIONS_REASON, validate_export_run, validate_scope,
                              workbook_groups, read_workbook_proof, record_forms,
                              _validate_financial_attachments)
from coretax_pdf import (attachment_declarations, verified_declarations, pdf_custody,
                         copy_held_pdfs, _verify_stream)
from coretax_json_capture import verified_json_names, json_custody, copy_held_json, verify_existing_json
from .paths import (FAKTUR_AUDIT_NAME, FAKTUR_CSV_FILENAME, FAKTUR_OUTPUT_FOLDER, FAKTUR_WORKBOOK_NAME, SPT_EXPORT_FOLDER,
                    UNVERIFIED_TAXPAYER_FOLDER_NAME, safe_taxpayer_name, reject_windows_device_component,
                    unified_year_folder, separate_output_child)
from .output_windows import DirectoryGuard, locked_file, move_no_replace as _move_no_replace


def _cancel(check_cancel):
    if check_cancel:
        check_cancel()


def _safe_path(path):
    """Inspect lexical ancestors before normalization can hide a junction."""
    path = Path(path).absolute()
    for component in (path, *path.parents):
        try:
            info = component.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 1024:
            raise ValueError('Downloads/output path cannot use a symbolic link or reparse point')
    return Path(os.path.abspath(path))


def _identity(info):
    return info.st_dev, info.st_ino


def _file_state(info):
    return (*_identity(info), info.st_size, info.st_mtime_ns)


@contextmanager
def _open_workbook(path):
    path = _safe_path(path)
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode):
        raise ValueError('Invalid workbook file type')
    with path.open('rb') as stream:
        opened = os.fstat(stream.fileno())
        if not stat.S_ISREG(opened.st_mode) or _file_state(opened) != _file_state(before):
            raise ValueError('Workbook identity changed while opening')
        _safe_path(path)
        yield stream
        if (_file_state(os.fstat(stream.fileno())) != _file_state(before)
                or _file_state(_safe_path(path).lstat()) != _file_state(before)):
            raise ValueError('Workbook changed while being inspected')


def _fingerprint(path):
    result = hashlib.sha256()
    with _open_workbook(path) as stream:
        state = _file_state(os.fstat(stream.fileno()))
        for chunk in iter(lambda: stream.read(1048576), b''):
            result.update(chunk)
    return (*state, result.hexdigest())


def _directories(path):
    path = _safe_path(path)
    result = {}
    for component in (path, *path.parents):
        if component.exists():
            info = component.lstat()
            if not stat.S_ISDIR(info.st_mode):
                raise ValueError('Invalid Downloads/output directory')
            result[str(component)] = _identity(info)
    return result


def _check_directories(expected):
    for name, identity in expected.items():
        path = _safe_path(name)
        if not path.is_dir() or _identity(path.lstat()) != identity:
            raise ValueError('Downloads/output directory changed since consent')


def _include_directories(expected, path):
    for name, identity in _directories(path).items():
        if name in expected and expected[name] != identity:
            raise ValueError('Downloads/output directory changed during publication')
        expected[name] = identity


def _case_component(parent, name):
    if parent.exists():
        if any(child.name != name and child.name.casefold() == name.casefold()
               for child in parent.iterdir()):
            raise ValueError('Downloads/output filename collision')


def taxpayer_directories(downloads, npwp):
    """Enumerate matching literal NPWP roots, independently of their display names."""
    npwp, _ = validate_scope(npwp, 2025)
    downloads = _safe_path(downloads)
    if not downloads.exists():
        return []
    if not downloads.is_dir():
        raise ValueError('Invalid Downloads directory')
    roots = []
    for child in downloads.iterdir():
        if child.name.startswith(f'{npwp} - '):
            child = _safe_path(child)
            if not child.is_dir() or not child.name.split(' - ', 1)[1].strip():
                raise ValueError('Invalid Downloads taxpayer directory')
            roots.append(child)
    return sorted(roots, key=lambda path: path.name.casefold())


def _scope_receipt(path, npwp, year, *, reader=locked_file):
    with reader(_safe_path(path)) as stream:
        workbook = coretax.load_workbook(stream, read_only=True)
        try:
            scope = coretax.summary_scope(workbook)
            if scope['npwp'] != npwp or scope['year'] != year:
                raise ValueError('Existing SPT workbook scope differs from requested scope')
            cell = workbook['Ringkasan']['B4' if scope['layout'] == 'operator-v1' else 'B6']
            if cell.data_type != 's':
                raise ValueError('Existing SPT workbook name is not literal text')
            return scope, safe_taxpayer_name(cell.value)
        finally:
            workbook.close()


def _year_receipts(folder, npwp, year, *, read_receipt=_scope_receipt, entry_limit=None):
    """Read all recognizable receipts without modifying any historical run."""
    folder = _safe_path(folder)
    if not folder.exists():
        return []
    if not folder.is_dir():
        raise ValueError('Invalid Downloads taxpayer year directory')
    entries = folder.iterdir()
    if entry_limit is not None:
        entries = list(islice(entries, entry_limit + 1))
        if len(entries) > entry_limit:
            raise ValueError('Taxpayer year directory exceeds the evidence scan limit')
    receipts = [folder / 'resume.xlsx']
    receipts.extend(child / 'resume.xlsx' for child in sorted(entries, reverse=True)
                    if SPT_EXPORT_FOLDER.fullmatch(child.name))
    result = []
    for receipt in receipts:
        receipt = _safe_path(receipt)
        if receipt.exists():
            scope, name = read_receipt(receipt, npwp, year)
            result.append((receipt, scope, name))
    return result


def _matching_scope_receipt(folder, run, *, read_receipt=_scope_receipt):
    receipts = _year_receipts(folder, run['npwp'], run['year'], read_receipt=read_receipt)
    if not receipts:
        return None
    canonical = folder / 'resume.xlsx'
    if receipts[0][0] == canonical:
        if receipts[0][1]['year_basis'] != run['year_basis']:
            raise ValueError('Existing SPT workbook scope differs from requested scope')
        return canonical
    for receipt, scope, _ in receipts:
        if scope['year_basis'] == run['year_basis']:
            return receipt
    raise ValueError('Existing SPT workbook scope differs from requested scope')


def _authoritative_root(root, npwp, *, read_receipt=_scope_receipt):
    """Resolve a root-wide display label across years using matching SPT receipts.

    Contradictory receipts in another year can still disqualify this root.
    The requested year's publication scope is checked separately.
    """
    authoritative = False
    for folder in root.iterdir():
        if not re.fullmatch(r'[0-9]{4}', folder.name) or not 1900 <= int(folder.name) <= 2100:
            continue
        for _, _, name in _year_receipts(folder, npwp, int(folder.name), read_receipt=read_receipt):
            authoritative |= root.name == f'{npwp} - {name}'
    return authoritative


def _parent(run, downloads, *, read_receipt=_scope_receipt):
    npwp, year = validate_scope(run['npwp'], run['year'])
    name = safe_taxpayer_name(run.get('taxpayer_name', ''))
    downloads = _safe_path(downloads)
    roots = taxpayer_directories(downloads, npwp)
    if len(roots) > 1:
        authoritative = [root for root in roots if _authoritative_root(root, npwp, read_receipt=read_receipt)]
        if len(authoritative) != 1:
            raise ValueError('Ambiguous taxpayer-year output directory; verified migration required')
        root = authoritative[0]
    elif roots:
        # Reuse even a Faktur-first provisional label. Renaming populated
        # roots would change historical publication paths; migration is separate.
        root = roots[0]
    else:
        component = f'{npwp} - {name}'
        reject_windows_device_component(component)
        _case_component(downloads, component)
        root = _safe_path(downloads / component)
    _case_component(root, str(year))
    parent = _safe_path(root / str(year))
    if parent.exists() and not parent.is_dir():
        raise ValueError('Invalid Downloads taxpayer year directory')
    _matching_scope_receipt(parent, run, read_receipt=read_receipt)
    return parent


DESKTOP_OUTPUT_POLICY = 'workbooks-pdfs-v1'


def _private_json(run):
    # An absent marker belongs to the historical publication/recovery contract.
    if 'desktop_output_policy' not in run:
        return False
    if run['desktop_output_policy'] != DESKTOP_OUTPUT_POLICY:
        raise ValueError('Unsupported desktop output policy')
    return True


def _published_json_names(run):
    names = verified_json_names(run)
    return [] if _private_json(run) else names


def _verify_published_outputs(run, folder, *, allow_extra=False):
    if not _private_json(run):
        coretax.verify_outputs(run, folder, **({'allow_extra': True} if allow_extra else {}))
        return None
    # Source JSON is held by publish_workbooks; only verify deliverable files here.
    _case_component(Path(folder), 'json')
    if (Path(folder) / 'json').exists():
        raise ValueError('Desktop result must not contain a JSON folder')
    with pdf_custody(run, folder):
        coretax._verify_workbook_outputs(run, folder, allow_extra=allow_extra)
    return None


def _selected(run):
    validate_export_run(run)
    groups = workbook_groups(run)
    names = sorted(groups) + ['resume.xlsx']  # Publish the new index last.
    mpn_name = coretax.mpn_filename(run)
    if mpn_name is not None:
        names.insert(-1, mpn_name)
    declared = run.get('output_files', names)
    if (not isinstance(declared, list) or any(not isinstance(name, str) for name in declared)
            or len(declared) != len(set(declared)) or set(declared) != set(names)):
        raise ValueError('Invalid workbook filename declaration')
    pdf_names = [item['relative_path'] for item in verified_declarations(run)]
    identities = _group_identities(groups)
    if mpn_name is not None:
        identities[mpn_name] = _mpn_identity(run)
    return [*pdf_names, *_published_json_names(run), *names], identities


def _mpn_identity(run):
    return ('mpn', (('MPN', str(run['year']), ''),))


def _group_identities(groups, *, legacy=False):
    result = {}
    for name, records in groups.items():
        identities = []
        for record in records:
            meta = record['meta']
            identity = (meta['Jenis Pajak'], meta.get('Masa Pajak', ''), meta.get('Model SPT', ''))
            if identity not in identities:
                identities.append(identity)
        result[name] = ('legacy' if legacy else 'model', tuple(identities))
    return result


def _workbook_scope(run, path, relative):
    """Bind physical filenames and exact first-form links without run.json."""
    try:
        with _open_workbook(path) as stream:
            workbook = coretax.load_workbook(stream, data_only=False)
            try:
                mpn_proof = coretax.read_mpn_proof(workbook)
                if mpn_proof is not None:
                    if (relative != f"MPN_{run['year']}.xlsx"
                            or mpn_proof['scope'] != [run['npwp'], run['year'], run['year_basis']]):
                        raise ValueError('Existing MPN scope/NPWP cannot authorize overwrite')
                    identity = ('MPN', str(run['year']), '')
                    return ({relative: _mpn_identity(run)}, [(relative, identity, "'MPN'!A1")], False, [])
                proof = read_workbook_proof(workbook)
                targets = None
                locations = []
                nested_pdfs = False
                if proof is not None:
                    if any(proof[key] != run[key] for key in ('npwp', 'year', 'year_basis')):
                        raise ValueError('Existing workbook scope/NPWP cannot authorize overwrite')
                    source = proof
                    nested_pdfs = any(item['status'] == 'COMPLETE'
                                      and item['relative_path'].startswith('attachments/')
                                      for record in proof['records']
                                      for item in record.get('attachments', []))
                    if relative == 'resume.xlsx':
                        raise ValueError('Unknown resume workbook scope')
                    offset = 0
                    for record in source['records']:
                        title = workbook.sheetnames[offset].replace("'", "''")
                        locations.append(f"'{title}'!A1")
                        offset += len(record_forms(record))
                else:
                    scope = coretax.summary_scope(workbook)
                    if any(scope[key] != run[key] for key in ('npwp', 'year', 'year_basis')):
                        raise ValueError('Existing workbook scope/NPWP cannot authorize overwrite')
                    rows = list(workbook['Daftar SPT'].iter_rows(min_row=5, min_col=1, max_col=5))
                    records = [{'meta': {'Jenis Pajak': row[1].value, 'Masa Pajak': row[3].value,
                                         'Model SPT': row[4].value}} for row in rows]
                    if scope['record_count'] != len(records):
                        raise ValueError('Existing workbook scope count cannot be verified')
                    source = {'records': records}
                    links = [row[0].hyperlink for row in rows]
                    if relative == 'resume.xlsx':
                        targets = [link.target if link else None for link in links]
                        locations = [link.location if link else None for link in links]
                    else:
                        nested_pdfs = any(row[2].value == 'COMPLETE'
                                          and isinstance(row[5].value, str)
                                          and row[5].value.startswith('attachments/')
                                          for row in workbook['Audit'].iter_rows(min_col=1, max_col=6))
                        form_locations = {"'" + title.replace("'", "''") + "'!A1"
                                          for title in workbook.sheetnames
                                          if title not in {'Ringkasan', 'Daftar SPT', 'Audit'}}
                        for link in links:
                            location = (link.target[1:] if link and link.target
                                        and link.target.startswith('#') else None)
                            if location not in form_locations:
                                raise ValueError('Existing workbook first-form sheet link cannot be verified')
                            locations.append(location)
                for legacy in (False, True):
                    try:
                        groups = workbook_groups(source, legacy=legacy)
                    except (ValueError, TypeError):
                        continue
                    if relative == 'resume.xlsx':
                        filenames = {id(record): name for name, records in groups.items() for record in records}
                        expected = [filenames[id(record)] for record in source['records']]
                        if targets != expected:
                            continue
                    elif set(groups) != {relative}:
                        continue
                    references = []
                    record_identities = []
                    for record, location in zip(source['records'], locations):
                        meta = record['meta']
                        identity = (meta.get('Jenis Pajak'), meta.get('Masa Pajak'), meta.get('Model SPT'))
                        filename = filenames[id(record)] if relative == 'resume.xlsx' else relative
                        references.append((filename, identity, location))
                        if proof is not None and 'record_id' in record:
                            record_identities.append((record['record_id'], identity))
                    identities = _group_identities(groups, legacy=legacy)
                    if relative == 'resume.xlsx':
                        mpn = coretax.read_resume_mpn(workbook)
                        if mpn is not None:
                            identities[mpn['filename']] = _mpn_identity(run)
                            references.append((mpn['filename'], ('MPN', str(run['year']), ''), "'MPN'!A1"))
                    return identities, references, nested_pdfs, record_identities
                raise ValueError('Unknown workbook filename or literal period/model scope')
            finally:
                workbook.close()
    except (ValueError, OSError):
        raise
    except Exception as error:
        raise ValueError('Existing workbook scope cannot be verified') from error

def _pdf_files(folder):
    # The existing workbook scan rejects every reparse point before this scan.
    roots = (child for child in folder.iterdir()
             if not (unified_year_folder(folder) and child.is_dir() and separate_output_child(child.name)))
    return {path.relative_to(folder).as_posix() for child in roots
            for path in ((child,) if child.is_file() else child.rglob('*'))
            if path.suffix.casefold() == '.pdf' and path.is_file()}


def _json_files(folder):
    # Call after workbook_files has rejected reparse points in the entire tree.
    _case_component(folder, 'json')
    return {path.relative_to(folder).as_posix() for path in (folder / 'json').rglob('*')
            if path.suffix.casefold() == '.json' and path.is_file()}


def _approved_existing_pdfs(run, target, actual, corporate_files, *, validate_all=False):
    selected = {item['relative_path']: item for item in verified_declarations(run)
                if item['relative_path'] in actual}
    if not selected and not validate_all:
        return
    old, record_ids = {}, {}
    for name in corporate_files:
        path = coretax.output_path(target, name)
        before = _fingerprint(path)
        with _open_workbook(path) as stream:
            workbook = coretax.load_workbook(stream, data_only=False)
            try:
                proof = read_workbook_proof(workbook)
                if proof is not None:
                    for record in proof['records']:
                        for attachment in record.get('attachments', []):
                            relative = attachment.get('relative_path')
                            if relative not in selected and not (validate_all and attachment['status'] == 'COMPLETE'):
                                continue
                            if (relative in old or attachment['status'] != 'COMPLETE'
                                    or (relative in selected and record.get('record_id') != selected[relative]['record_id'])):
                                raise ValueError('Existing financial PDF lacks its bound workbook proof')
                            old[relative] = dict(attachment)
                            record_ids[relative] = record.get('record_id')
                else:
                    scope = coretax.summary_scope(workbook)
                    for row in workbook['Audit'].iter_rows(
                            min_row=4 if scope['layout'] == 'operator-v1' else 5, max_col=6):
                        relative = row[5].value
                        if relative not in selected and not (validate_all and row[2].value == 'COMPLETE'):
                            continue
                        if (relative in old or (relative in selected and row[0].value != selected[relative]['record_id'])
                                or row[2].value != 'COMPLETE' or not row[5].hyperlink
                                or row[5].hyperlink.target != relative):
                            raise ValueError('Existing financial PDF lacks its bound Audit declaration')
                        old[relative] = {'label': row[1].value, 'status': row[2].value,
                                         'bytes': row[3].value, 'hash': row[4].value,
                                         'relative_path': relative}
                        record_ids[relative] = row[0].value
            finally:
                workbook.close()
        if _fingerprint(path) != before:
            raise ValueError('Existing financial PDF Audit scope changed during inspection')
    if not set(selected) <= set(old):
        raise ValueError('Existing financial PDF Audit scope cannot authorize replacement')
    if validate_all:
        scope = [run['npwp'], run['year'], run['year_basis']]
        for relative in sorted(old.keys() - selected.keys()):
            # Legacy Audit has no period/model DTO: use only its observed ID and
            # scope-checked corporate workbook identity, never invent source values.
            record = {'record_id': record_ids[relative], 'scope': scope,
                      'meta': {'Jenis Pajak': 'PPh Badan'}, 'attachments': [old[relative]]}
            _validate_financial_attachments(record, scope, set())
            path = _safe_path(coretax.output_path(target, relative))
            with DirectoryGuard() as guard:
                guard.include(_directories(path.parent))
                with locked_file(path) as stream:
                    _verify_stream(stream, old[relative])
    records = []
    for record in run['records']:
        items = [old[item['relative_path']] for item in record.get('attachments', [])
                 if item.get('relative_path') in old]
        if items:
            records.append({**record, 'attachments': items})
    previous = {**run, 'records': records}
    previous['output_attachments'] = attachment_declarations(previous)
    # Physical old proof, not new replacement metadata, authorizes the held bytes.
    with pdf_custody(previous, target):
        pass

def _inspect(run, downloads, target, *, historical=False):
    names, selected_identities = _selected(run)
    parent = _parent(run, downloads)
    target = _safe_path(target)
    if not (target == parent or (target.parent == parent and SPT_EXPORT_FOLDER.fullmatch(target.name))) or not target.is_dir():
        raise ValueError('Output destination changed or is outside the approved Downloads scope')
    directories = _directories(target)
    actual = coretax.workbook_files(target)
    actual_pdfs = _pdf_files(target)
    actual_json = _json_files(target)
    folded = {}
    for name in sorted(actual | actual_pdfs | actual_json | set(names)):
        if name.casefold() in folded and folded[name.casefold()] != name:
            raise ValueError('Existing workbook filename collision')
        folded[name.casefold()] = name
    if 'resume.xlsx' not in actual:
        if target != parent or actual or actual_pdfs or actual_json:
            raise ValueError('Existing output scope has no known resume.xlsx')
        return {'target': str(target), 'scope': (run['npwp'], run['year'], run['year_basis']),
                'selected_files': names, 'files': [], 'directories': directories,
                'workbooks': {}, 'attachments': {}, 'json': {},
                'legacy_layout': False, 'period_identity_conflict': False}
    fingerprints, identities, indexed = {}, {}, {}
    physical_references, resume_references = [], []
    physical_ids = {}
    nested_pdfs = False
    for name in sorted(actual):
        path = coretax.output_path(target, name)
        _include_directories(directories, path.parent)
        before = _fingerprint(path)
        declared, references, workbook_nested_pdfs, record_identities = _workbook_scope(run, path, name)
        if _fingerprint(path) != before:
            raise ValueError('Workbook changed while inspecting output scope')
        fingerprints[name] = before
        if name == 'resume.xlsx':
            indexed = declared
            resume_references = references
        else:
            for identifier, identity in record_identities:
                if identifier in physical_ids:
                    raise ValueError('Existing physical workbooks contain a duplicate return identifier')
                physical_ids[identifier] = (name, identity)
            identities.update(declared)
            physical_references.extend(references)
            nested_pdfs = nested_pdfs or workbook_nested_pdfs
    if any(identities.get(name) != identity for name, identity in indexed.items()):
        raise ValueError('Existing resume references an unknown workbook scope')
    for name in indexed:
        expected_links = [reference for reference in physical_references if reference[0] == name]
        actual_links = [reference for reference in resume_references if reference[0] == name]
        if actual_links != expected_links:
            raise ValueError('Existing resume first-form sheet link differs from its literal model scope')
    if any(name in identities and identities[name] != identity
           for name, identity in selected_identities.items()):
        raise ValueError('Tax type or literal period filename collision with existing output scope')
    period_identity_conflict = False
    for name, records in workbook_groups(run).items():
        for record in records:
            previous = physical_ids.get(record.get('record_id'))
            if previous is None or previous[0] == name:
                continue
            meta = record['meta']
            tax, period, model = previous[1]
            if (tax, model) != (meta.get('Jenis Pajak'), meta.get('Model SPT')):
                raise ValueError('Existing return identifier has a different tax/model identity')
            if period != meta.get('Masa Pajak'):
                period_identity_conflict = True
    pdf_states = {}
    for name in sorted(actual_pdfs):
        path = coretax.output_path(target, name)
        _include_directories(directories, path.parent)
        pdf_states[name] = _fingerprint(path)
    json_states = {}
    for name in sorted(actual_json):
        path = coretax.output_path(target, name)
        _include_directories(directories, path.parent)
        json_states[name] = _fingerprint(path)
    # Existing selected paths are immutable evidence, even with overwrite consent.
    if not _private_json(run):
        verify_existing_json(run, target)
    corporate_files = [name for name, (_, entries) in identities.items()
                       if any(tax == 'PPh Badan' for tax, period, model in entries)]
    flat_selected_pdfs = any('/' not in item['relative_path'] for item in verified_declarations(run))
    # A new flat export must not leave old nested declarations in the same set.
    legacy_layout = (any(layout == 'legacy' for layout, entries in identities.values())
                     or (flat_selected_pdfs and nested_pdfs))
    _approved_existing_pdfs(run, target, actual_pdfs, corporate_files,
                            validate_all=historical or legacy_layout or period_identity_conflict)
    for name, fingerprint in {**fingerprints, **pdf_states, **json_states}.items():
        if _fingerprint(coretax.output_path(target, name)) != fingerprint:
            raise ValueError('Existing output bytes changed during consent inspection')
    _check_directories(directories)
    return {'target': str(target), 'scope': (run['npwp'], run['year'], run['year_basis']),
            'selected_files': names,
            'files': [name for name in names if name in actual | actual_pdfs | actual_json],
            'directories': directories, 'workbooks': fingerprints, 'attachments': pdf_states,
            'json': json_states,
            'legacy_layout': legacy_layout, 'period_identity_conflict': period_identity_conflict}


def existing_outputs(run, downloads):
    """Return a private snapshot of the latest recognizable export, without writing."""
    _selected(run)
    parent = _parent(run, downloads)
    if not parent.exists():
        return None
    snapshot = _inspect(run, downloads, parent)
    if not snapshot['workbooks']:
        # A new canonical index must not silently bypass the validation that
        # previously guarded the separate-result migration. Inspect matching
        # historical receipts in place, including every declared complete PDF
        # and the resume-to-first-form links. Never authorize their replacement.
        for receipt, scope, _ in _year_receipts(parent, run['npwp'], run['year']):
            if receipt.parent != parent and scope['year_basis'] == run['year_basis']:
                _inspect(run, downloads, receipt.parent, historical=True)

    # Historical timestamp folders are read-only. A conflicting canonical
    # scope must be explicitly resolved; never fork or silently overwrite it.
    if (_private_json(run) and (parent / 'json').exists()
            or snapshot['legacy_layout'] or snapshot['period_identity_conflict']):
        raise ValueError('Canonical SPT output requires migration or scope conflict resolution')
    return snapshot


def _revalidate(run, downloads, snapshot):
    # Snapshot mengikat target dan versi file yang telah diperiksa. Perubahan
    # sesudahnya tidak ikut diizinkan oleh persetujuan sebelumnya.
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get('target'), str):
        raise ValueError('Invalid output consent snapshot')
    try:
        current = existing_outputs(run, downloads)
    except FileNotFoundError as error:
        raise ValueError('Output changed since consent') from error
    if current != snapshot:
        raise ValueError('Output changed since consent; review the new snapshot')


def _copy_verified(original, target):
    before = _fingerprint(original)
    _safe_path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(original, target)
    copied = _fingerprint(target)
    if before != _fingerprint(original) or before[-1] != copied[-1]:
        raise OSError('Workbook copy verification failed')
    return copied


def _check_files(target, states):
    workbooks = {name for name in states if name.endswith('.xlsx')}
    pdfs = {name for name in states if name.endswith('.pdf')}
    jsons = {name for name in states if name.endswith('.json')}
    if (coretax.workbook_files(target) != workbooks or _pdf_files(target) != pdfs
            or _json_files(target) != jsons):
        raise ValueError('Output workbook/PDF/JSON set changed during publication')
    for name, fingerprint in states.items():
        if _fingerprint(coretax.output_path(target, name)) != fingerprint:
            raise ValueError('Output workbook changed during publication')


def _prepare_directory(folder, guard, directories):
    _check_directories(directories)
    _safe_path(folder).mkdir(parents=True, exist_ok=True)
    _include_directories(directories, folder)
    guard.include(directories)


def _release_tree(folder, guard, directories):
    names = [name for name in directories if Path(name).is_relative_to(folder)]
    for name in sorted(names, key=lambda value: len(Path(value).parts), reverse=True):
        guard.release(name)
        del directories[name]


def _remove_owned(folder, identity, guard, directories):
    """Remove contents while their directory handles still pin the owned tree."""
    if folder.exists():
        _safe_path(folder)
        if _identity(folder.lstat()) != identity:
            raise ValueError('Temporary output directory identity changed; cleanup refused')
        _include_directories(directories, folder)
        guard.include(directories)
        for child in folder.iterdir():
            info = _safe_path(child).lstat()
            if stat.S_ISDIR(info.st_mode):
                _remove_owned(child, _identity(info), guard, directories)
            elif stat.S_ISREG(info.st_mode):
                child.unlink()
            else:
                raise ValueError('Unknown temporary output file type; cleanup refused')
        # The parent remains held. rmdir cannot recurse through a raced leaf junction.
        guard.release(folder)
        directories.pop(str(folder), None)
        folder.rmdir()


def _attachment_scope_folder(run, downloads, check_cancel, *, suffix, read_receipt=_scope_receipt):
    """Resolve the same SPT destination for independently published attachments."""
    if suffix not in ('faktur', 'kkp-ews'):
        raise ValueError('Invalid attachment output type')
    check_cancel()
    audit_only = not run.get('taxpayer_name')
    scope = dict(run, taxpayer_name=UNVERIFIED_TAXPAYER_FOLDER_NAME) if audit_only else run
    year_folder = _parent(scope, downloads, read_receipt=read_receipt)
    resume = _matching_scope_receipt(year_folder, scope, read_receipt=read_receipt)
    return year_folder, resume, audit_only and resume is None


def _folder_snapshot(folder, guard, directories):
    """Bind a flat existing output folder to the exact files approved for replacement."""
    _include_directories(directories, folder)
    guard.include(directories)
    snapshot = {}
    for child in sorted(folder.iterdir()):
        info = child.lstat()
        if (not stat.S_ISREG(info.st_mode)
                or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError('Existing output folder contains an unsupported entry')
        snapshot[child.name] = _fingerprint(child)
    return snapshot


def _replace_faktur_output(staging, final, prior, states, guard, directories, check_cancel, confirm):
    """Replace a consented Detail Faktur folder and restore it on any failure."""
    from coretax_browser import CaptureCancelled

    if not confirm(final, sorted(prior)):
        raise CaptureCancelled('Existing Detail Faktur output was kept by user choice')
    check_cancel()
    if _folder_snapshot(final, guard, directories) != prior:
        raise ValueError('Output changed since consent')
    identity = _identity(staging.lstat())
    backup = final.parent / f'.spt-previous-faktur-{uuid.uuid4().hex}'
    _release_tree(final, guard, directories)
    _move_no_replace(final, backup)
    backup_identity = _identity(backup.lstat())
    _include_directories(directories, backup)
    guard.include(directories)
    _release_tree(staging, guard, directories)
    try:
        _move_no_replace(staging, final)
        _include_directories(directories, final)
        guard.include(directories)
        check_cancel()
        if (_identity(final.lstat()) != identity or {child.name for child in final.iterdir()} != set(states)
                or any(_fingerprint(final / name) != state for name, state in states.items())):
            raise ValueError('Invoice output set changed during publication')
    except BaseException:
        if final.exists():
            _remove_owned(final, identity, guard, directories)
        _release_tree(backup, guard, directories)
        _move_no_replace(backup, final)
        _include_directories(directories, final)
        guard.include(directories)
        raise
    _remove_owned(backup, backup_identity, guard, directories)


def publish_faktur(source, downloads, job_id, digests, check_cancel, *, scope, complete=False,
                   confirm_replacement=None):
    """Publish the checked workbook and audit, retaining CSV exports for partial jobs."""
    if not re.fullmatch(r'[0-9a-f]{32}', job_id):
        raise ValueError('Invalid invoice job identifier')
    check_cancel()
    source, downloads = _safe_path(source), _safe_path(downloads)
    home, resume, audit_only = _attachment_scope_folder(scope, downloads, check_cancel, suffix='faktur')
    _case_component(home, FAKTUR_OUTPUT_FOLDER)
    parent = home
    final = _safe_path(home / FAKTUR_OUTPUT_FOLDER)
    replacing = final.exists()
    if replacing and confirm_replacement is None:
        raise FileExistsError('Existing Detail Faktur output requires explicit replacement consent')
    directories = _directories(source)
    _include_directories(directories, parent)
    with DirectoryGuard() as guard, ExitStack() as opened:
        guard.include(directories)
        if resume is not None:
            workbook = coretax.load_workbook(opened.enter_context(locked_file(resume)), read_only=True)
            try:
                previous = coretax.summary_scope(workbook)
                if any(previous[key] != scope[key] for key in ('npwp', 'year', 'year_basis')):
                    raise ValueError('Existing SPT workbook scope differs from invoice scope')
            finally:
                workbook.close()
        _prepare_directory(parent, guard, directories)
        _case_component(parent, FAKTUR_OUTPUT_FOLDER)
        files = sorted(child.name for child in source.iterdir())
        if FAKTUR_AUDIT_NAME not in files or set(files) != set(digests) or any(
                name != FAKTUR_AUDIT_NAME and not FAKTUR_CSV_FILENAME.fullmatch(name) for name in files):
            raise ValueError('Unexpected invoice output set')
        if audit_only:
            files = [FAKTUR_AUDIT_NAME]
        prior = _folder_snapshot(final, guard, directories) if replacing else None
        staging = Path(tempfile.mkdtemp(prefix='.spt-faktur-', dir=parent))
        identity = _identity(staging.lstat())
        states = {}
        retain_staging = False
        try:
            _include_directories(directories, staging)
            guard.include(directories)
            with diagnostics.measure('faktur', operation='faktur', faktur_boundary='pub_copy'):
                for name in files:
                    check_cancel()
                    with locked_file(source / name):
                        states[name] = _copy_verified(source / name, staging / name)
                        if states[name][-1] != digests[name]:
                            raise ValueError('Invoice CSV changed after capture')
            if not audit_only:
                from .faktur import FakturIncomplete
                from .faktur_excel import write_faktur_workbook

                workbook_path = staging / FAKTUR_WORKBOOK_NAME
                try:
                    with diagnostics.measure('faktur', operation='faktur', faktur_boundary='workbook'):
                        with ExitStack() as csv_inputs:
                            for name in files:
                                check_cancel()
                                path = staging / name
                                csv_inputs.enter_context(locked_file(path))
                                if _fingerprint(path) != states[name]:
                                    raise ValueError('Invoice CSV changed before workbook generation')
                            write_faktur_workbook(staging, files, workbook_path, check_cancel)
                except (FakturIncomplete, OSError):
                    workbook_path.unlink(missing_ok=True)
                else:
                    with diagnostics.measure('faktur', operation='faktur', faktur_boundary='pub_finalize'):
                        states[FAKTUR_WORKBOOK_NAME] = _fingerprint(workbook_path)
                        if complete:
                            for name in files:
                                check_cancel()
                                if name != FAKTUR_AUDIT_NAME:
                                    (staging / name).unlink()
                                    del states[name]
            check_cancel()
            _check_directories(directories)
            if replacing:
                with diagnostics.measure('faktur', operation='faktur', faktur_boundary='pub_replace'):
                    _replace_faktur_output(staging, final, prior, states, guard, directories,
                                           check_cancel, confirm_replacement)
                return final, audit_only
            _release_tree(staging, guard, directories)
            _move_no_replace(staging, final)
            verified = False
            try:
                _include_directories(directories, final)
                guard.include(directories)
                if (_identity(final.lstat()) != identity or {child.name for child in final.iterdir()} != set(states)
                        or any(_fingerprint(final / name) != state for name, state in states.items())):
                    raise ValueError('Invoice output set changed during publication')
                verified = True
                check_cancel()
            except BaseException:
                retain_staging = not verified
                if _identity(final.lstat()) == identity:
                    _release_tree(final, guard, directories)
                    _move_no_replace(final, staging)
                raise
            return final, audit_only
        finally:
            if not retain_staging:
                with diagnostics.measure('faktur', operation='faktur', faktur_boundary='pub_cleanup'):
                    _remove_owned(staging, identity, guard, directories)


@dataclass
class _Displaced:
    path: Path
    private: Path
    captured: bool = False
    uncertain: bool = False
    lock: ExitStack | None = None
    fingerprint: tuple | None = None
    archived: bool = False

    def capture(self, source):
        if self.path.exists():
            raise FileExistsError('Temporary recovery filename is already occupied')
        try:
            _move_no_replace(source, self.path)
        except BaseException:
            # Journal the on-disk result even if an interruption follows a successful move.
            self.captured = self.path.exists()
            self.uncertain = self.captured and source.exists()
            raise
        self.captured = True

    def exists(self):
        return self.captured and self.path.exists()

    def preserve(self, guard, directories):
        if not self.exists():
            return None
        if self.uncertain:
            raise ValueError('Temporary recovery file ownership cannot be established')
        if self.lock is None:
            lock = ExitStack()
            try:
                lock.enter_context(locked_file(self.path))
                current = _fingerprint(self.path)
                if self.fingerprint is not None and current != self.fingerprint:
                    raise ValueError('Displaced workbook changed while recovery was pending')
            except BaseException:
                lock.close()
                raise
            self.lock = lock
            self.fingerprint = current
        if not self.archived:
            _prepare_directory(self.private.parent, guard, directories)
            _copy_verified(self.path, self.private)
            self.archived = True
        return self.fingerprint

    def close(self):
        lock, self.lock = self.lock, None
        if lock is not None:
            lock.close()


@dataclass
class _Replacement:
    destination: Path
    staged: Path
    original: _Displaced | None
    removed: _Displaced
    new_state: tuple


class _RecoveryRequired(RuntimeError):
    def __init__(self, recovery, retained):
        self.recovery = recovery
        self.retained = retained
        detail = ('; same-volume recovery files retained at ' + ', '.join(map(str, retained))) if retained else ''
        super().__init__(f'Output rollback blocked{detail}; recovery files retained at {recovery}')


def _displaced(destination, private):
    # Keeping the actual file in the same parent also keeps that existing leaf
    # nonempty between capture and installation. This name is not a workbook.
    return _Displaced(destination.parent / f'.spt-{uuid.uuid4().hex}.recovery', private)


def _rollback(entries, guard, directories):
    errors = []
    for entry in reversed(entries):
        try:
            _check_directories(directories)
            if entry.original is not None:
                entry.original.preserve(guard, directories)
            if not entry.staged.exists() and entry.destination.exists():
                # Capture the actual current file; never replace a third party's version.
                entry.removed.capture(entry.destination)
                actual = entry.removed.preserve(guard, directories)
                if actual != entry.new_state:
                    entry.removed.close()
                    _move_no_replace(entry.removed.path, entry.destination)
                    raise ValueError('Output changed after publication; its actual version was kept')
            if entry.original is not None and entry.original.exists():
                if entry.destination.exists():
                    raise FileExistsError('An unapproved workbook occupies the recovery destination')
                entry.original.close()
                _move_no_replace(entry.original.path, entry.destination)
        except BaseException as error:
            # Even an interrupt must preserve the other journaled versions.
            # The caller converts collected failures into _RecoveryRequired.
            errors.append(error)
    return errors


def _clean_displaced(entries, guard, directories):
    retained = []
    for entry in entries:
        for item in (entry.original, entry.removed):
            if item is not None and item.exists():
                try:
                    item.preserve(guard, directories)
                    item.close()
                    item.path.unlink()
                except BaseException:
                    # This path is outside staging: cleanup cannot delete its only copy.
                    # The caller raises _RecoveryRequired for every retained path,
                    # including an interrupt that prevented recovery or cleanup.
                    retained.append(item.path)
    return retained


def _replace_selected(run, downloads, snapshot, staging, recovery, check_cancel, guard, directories, *, source):
    from .publication_recovery import PublicationJournal
    target = Path(snapshot['target'])
    names = snapshot['selected_files']
    states = {**snapshot['workbooks'], **snapshot['attachments'], **snapshot.get('json', {})}
    backup = recovery / 'backup'
    _prepare_directory(backup, guard, directories)
    for name in names:
        _cancel(check_cancel)
        if name in states:
            _check_directories(directories)
            saved = coretax.output_path(backup, name)
            _prepare_directory(saved.parent, guard, directories)
            copied = _copy_verified(coretax.output_path(target, name), saved)
            if copied[-1] != states[name][-1]:
                raise ValueError('Output changed before its recovery copy was made')
    _revalidate(run, downloads, snapshot)
    new_states = {name: _fingerprint(coretax.output_path(staging, name)) for name in names}
    journal = PublicationJournal(source, downloads, snapshot, recovery, directories)
    entries = []
    pdf_locks = ExitStack()
    pdf_names = {item['relative_path'] for item in verified_declarations(run)}
    json_names = set(_published_json_names(run))
    try:
        for name in names:
            _cancel(check_cancel)
            _check_directories(directories)
            destination = coretax.output_path(target, name)
            if name in states:
                if _fingerprint(destination) != states[name]:
                    raise ValueError('Output workbook changed before replacement')
            elif destination.exists():
                raise ValueError('Unapproved workbook appeared before replacement')
            container = target
            for component in destination.relative_to(target).parts[:-1]:
                # Reject an empty directory alias as well as aliases containing workbooks.
                _case_component(container, component)
                container = container / component
            _prepare_directory(destination.parent, guard, directories)
            entry = _Replacement(destination, coretax.output_path(staging, name),
                _displaced(destination, coretax.output_path(recovery / 'displaced', name))
                    if name in states else None,
                _displaced(destination, coretax.output_path(recovery / 'removed', name)), new_states[name])
            # Catat entri sebelum pemindahan pertama agar rollback mengetahui
            # file yang mungkin sudah berpindah ketika interupsi terjadi.
            entries.append(entry)
            journal.record(name, entry, states.get(name), directories)
            if entry.original is not None:
                entry.original.capture(destination)
                if entry.original.preserve(guard, directories) != states[name]:
                    raise ValueError('Actual displaced workbook differs from the approved consent snapshot')
            _cancel(check_cancel)
            _check_directories(directories)
            _move_no_replace(entry.staged, destination)
            if name in pdf_names | json_names:
                pdf_locks.enter_context(locked_file(destination))
                if _fingerprint(destination) != new_states[name]:
                    raise ValueError('Financial PDF bytes/identity changed at native publication')
            states[name] = new_states[name]
        _cancel(check_cancel)
        _check_directories(directories)
        _check_files(target, states)
        _verify_published_outputs(run, target, allow_extra=True)
        _cancel(check_cancel)
        journal.finish('committed')
    except BaseException as failure:
        diagnostics.record('publish.rollback', phase='rollback', level='WARNING', error=failure)
        # Deny-delete PDF readers must close before the native rollback moves.
        pdf_locks.close()
        errors = _rollback(entries, guard, directories)
        retained = _clean_displaced(entries, guard, directories)
        if errors or retained:
            recovery_error = _RecoveryRequired(recovery, retained)
            try:
                journal.retain(retained)
            except OSError:
                recovery_error.add_note('The existing private recovery notice could not be refreshed')
            raise recovery_error from (errors[0] if errors else failure)
        try:
            journal.finish('restored')
        except OSError:
            failure.add_note('Prior output was restored; the private recovery journal remains pending')
        raise
    else:
        retained = _clean_displaced(entries, guard, directories)
        if retained:
            journal.retain(retained)
            raise _RecoveryRequired(recovery, retained)
    finally:
        pdf_locks.close()
        for entry in entries:
            for item in (entry.original, entry.removed):
                if item is not None:
                    item.close()
    return target, journal.notice, new_states


@diagnostics.traced('publish')
def publish_workbooks(run, source, downloads, job_id, check_cancel=None, *,
                      overwrite=False, expected_outputs=None):
    # Accounting JSON stays private, held across the workbook-only publication.
    """Publish only declared verified outputs under the selected consent snapshot.

    Hold MPN evidence while the existing transaction validates scope, SPT JSON,
    PDF and physical workbook proof. Return the final folder after readback;
    cancellation, changed evidence or replacement races raise and preserve the
    rollback/recovery contract. Never copy arbitrary private job files."""
    with ExitStack() as custody:
        custody.enter_context(coretax.mpn_custody(run, source, check_cancel))
        if _private_json(run):
            custody.enter_context(json_custody(run, source, published=False, check_cancel=check_cancel))
        return _publish_workbooks(run, source, downloads, job_id, check_cancel,
                                  overwrite=overwrite, expected_outputs=expected_outputs)


def _refuse_sectionless_publication(run):
    """Option C, fail-closed half: nothing captured means nothing published.

    A publication with zero sections in every selected SPT is refused before a
    single file is written. The export/CLI paths keep their audited PARTIAL
    behaviour (a json-only run still exits 2), so this gate lives here and not
    in ``validate_export_run``.
    """
    records = run['records']
    if (records and not any(record.get('sections') for record in records)
            and any(record.get('capture_complete') for record in records)):
        # A record that claims a completed capture but delivered nothing is a
        # contradiction, not a deliberate json-only PARTIAL (which the operator
        # already sees as PARTIAL with zero captures and must stay publishable).
        raise ValueError('A captured SPT delivered zero sections; '
                         f'publication is refused ({NO_SECTIONS_REASON}).')


def _publish_workbooks(run, source, downloads, job_id, check_cancel=None, *,
                       overwrite=False, expected_outputs=None):
    """Publish a new export, or replace only selected files with explicit consent."""
    if not isinstance(job_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', job_id):
        raise ValueError('Invalid job identifier')
    if type(overwrite) is not bool:
        raise ValueError('Overwrite consent must be an explicit boolean')
    _cancel(check_cancel)
    source, downloads = _safe_path(source), _safe_path(downloads)
    coretax.verify_outputs(run, source)
    _refuse_sectionless_publication(run)
    names, _ = _selected(run)
    parent = _parent(run, downloads)
    snapshot = expected_outputs if expected_outputs is not None else existing_outputs(run, downloads)
    if snapshot is not None:
        if not overwrite and any(name != 'resume.xlsx' for name in snapshot['files']):
            raise FileExistsError('Existing output requires explicit overwrite consent')
        if source.is_relative_to(downloads):
            raise ValueError('Overwrite recovery requires a private source outside Downloads')
        _revalidate(run, downloads, snapshot)
    _cancel(check_cancel)
    directories = dict(snapshot['directories']) if snapshot is not None else {}
    _include_directories(directories, parent)
    _include_directories(directories, source)
    with DirectoryGuard() as guard:
        guard.include(directories)
        _prepare_directory(parent.parent, guard, directories)
        staging = Path(tempfile.mkdtemp(prefix='.spt-', dir=parent.parent))
        staging_identity = _identity(staging.lstat())
        recovery = None
        recovery_notice = None
        retain_recovery = False
        retain_staging = False
        try:
            _include_directories(directories, staging)
            guard.include(directories)
            attachments = verified_declarations(run)
            pdf_names = {item['relative_path'] for item in attachments}
            json_names = set(_published_json_names(run))
            for item in attachments:
                staged = coretax.output_path(staging, item['relative_path'])
                _prepare_directory(staged.parent, guard, directories)
            # Salin PDF dari stream terverifikasi yang masih dipegang; membuka
            # ulang path saja dapat kehilangan identitas/byte yang diperiksa.
            with pdf_custody(run, source) as (items, streams):
                copy_held_pdfs(items, streams, staging)
            for name in json_names:
                _prepare_directory(coretax.output_path(staging, name).parent, guard, directories)
            if not _private_json(run):
                with json_custody(run, source, check_cancel=check_cancel) as (items, streams):
                    copy_held_json(items, streams, staging, check_cancel)
            for name in names:
                if name in pdf_names | json_names:
                    continue
                _cancel(check_cancel)
                original, staged = coretax.output_path(source, name), coretax.output_path(staging, name)
                _include_directories(directories, original.parent)
                _prepare_directory(staged.parent, guard, directories)
                _copy_verified(original, staged)
            with pdf_custody(run, staging):
                _verify_published_outputs(run, staging)
                # A real staged-PDF cancellation barrier runs with native
                # deny-write/delete readers held, not an unprotected checksum.
                _cancel(check_cancel)
                _check_directories(directories)
            if snapshot is not None:
                _revalidate(run, downloads, snapshot)
                if snapshot['workbooks']:
                    coretax.write_folder_resume(run, snapshot['target'], staging / 'resume.xlsx')
                _revalidate(run, downloads, snapshot)
                # Private copies may be on another drive; actual file moves never are.
                recovery = Path(tempfile.mkdtemp(prefix='.spt-publish-', dir=source.parent))
                recovery_identity = _identity(recovery.lstat())
                retain_recovery = True
                _include_directories(directories, recovery)
                guard.include(directories)
                result, recovery_notice, installed = _replace_selected(run, downloads, snapshot, staging, recovery,
                    check_cancel, guard, directories, source=source)
                retain_recovery = False
                if run['complete'] is True:
                    # Only a committed, verified replacement supplies old/new proof.
                    from .job_pruning import refresh_replaced_output_claims
                    prior = {**snapshot['workbooks'], **snapshot['attachments'], **snapshot.get('json', {})}
                    try:
                        refresh_replaced_output_claims(source, job_id, result, downloads, prior, installed)
                    except (OSError, ValueError, RecursionError, TimeoutError) as error:
                        diagnostics.record('jobs.seal_failed', reason='error', error=error, level='WARNING')
                return result
            if existing_outputs(run, downloads) is not None:
                raise FileExistsError('An export appeared during publication; overwrite consent is required')
            final = parent
            if final.exists():
                raise FileExistsError('Result folder already exists; overwrite consent is required')
            _cancel(check_cancel)
            staged_directories = {name: identity for name, identity in directories.items()
                                  if Path(name).is_relative_to(staging)}
            final_directories = {str(final / Path(name).relative_to(staging)): identity
                                 for name, identity in staged_directories.items()}
            pdf_states = {name: _fingerprint(coretax.output_path(staging, name))
                          for name in pdf_names | json_names}
            # The deny-delete readers must close before a native directory move.
            # Reacquire and compare the exact moved identities/bytes before
            # returning a result; quarantine an unsuccessful owned PDF tree.
            _release_tree(staging, guard, directories)
            try:
                _move_no_replace(staging, final)
                directories.update(final_directories)
                guard.include(directories)
                with pdf_custody(run, final):
                    for name, state in pdf_states.items():
                        if _fingerprint(coretax.output_path(final, name)) != state:
                            raise ValueError('Financial PDF changed across native directory publication')
                    _verify_published_outputs(run, final)
                    if attachments or json_names:
                        _cancel(check_cancel)
                return final
            except BaseException as failure:
                diagnostics.record('publish.rollback', phase='rollback', level='WARNING', error=failure)
                if ((attachments or json_names) and final.exists()
                        and _identity(final.lstat()) == staging_identity):
                    retain_staging = True
                    try:
                        _release_tree(final, guard, directories)
                        _move_no_replace(final, staging)
                        directories.update(staged_directories)
                        guard.include(directories)
                    except BaseException as quarantine_error:
                        raise _RecoveryRequired(staging, [final]) from quarantine_error
                    # Preserve the actual failed bytes, including a concurrent
                    # version, rather than deleting an unverified moved tree.
                    raise _RecoveryRequired(staging, []) from failure
                raise
        finally:
            # Staging/backup yang diperlukan untuk pemulihan harus tetap ada;
            # cleanup hanya menghapus pohon sementara yang terverifikasi milik kita.
            if not retain_staging:
                _remove_owned(staging, staging_identity, guard, directories)
            if recovery is not None and not retain_recovery:
                if recovery_notice is not None:
                    _safe_path(recovery_notice).unlink()
                # The journal is already committed and all public versions
                # verified. Remove its notice before retiring private copies so
                # death during cleanup cannot leave a dangling recovery pointer.
                _remove_owned(recovery, recovery_identity, guard, directories)
