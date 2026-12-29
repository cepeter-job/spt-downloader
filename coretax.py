"""Orkestrasi CLI Coretax dan publikasi Excel yang memeriksa kembali hasilnya.

Login CLI diselesaikan pengguna di browser. Validasi data bersama dipakai oleh
CLI dan worker desktop; batas keamanannya dijelaskan di docs/arsitektur.md.
"""
from spt_desktop import diagnostics
from spt_desktop.paths import reject_windows_device_component, unified_year_folder, separate_output_child
import argparse
from contextlib import contextmanager, ExitStack
from datetime import datetime
import hashlib
import os
import re
import shutil
import stat
import tempfile
from pathlib import Path
import sys
import time
from urllib.parse import urlparse

from openpyxl import load_workbook
from playwright.sync_api import Error as PlaywrightError, TimeoutError as PlaywrightTimeout, sync_playwright
from coretax_transport import system_ca_manager
from coretax_exporter import (validate_scope, validate_export_run, export_split_workbooks,
                             workbook_groups, detail_sheet_title as detail_sheet_title, record_sheet_titles,
                             workbook_proof, read_workbook_proof, workbook_sheet_titles, checked_title_plan,
                             export_workbook)
from coretax_browser import (SEARCH_URL, CoretaxLanguageMismatch, PortalAccessBlocked, SessionExpiring,
                             collect_inventory, bind_mpn_taxpayer, collect_details,
                             require_indonesian_search_route, trusted_origin, _atomic_checkpoint)
from coretax_pdf import attachment_declarations, pdf_custody, copy_held_pdfs
from coretax_json_capture import (JSON_OUTPUT_LAYOUT, json_output_names, json_custody,
                                  copy_held_json, verify_existing_json)
from coretax_resume_layout import summary_scope
import coretax_run_json
from coretax_mpn import mpn_filename, mpn_custody, require_mpn
from coretax_mpn_browser import collect_mpn
from coretax_mpn_export import (read_mpn_proof, verify_mpn_workbook,
                                read_resume_mpn, resume_mpn_declaration)

BASE = Path(__file__).resolve().parent


def verify_workbook(path, run, *, include_details=True, include_administration=True):
    """Cocokkan scope, status, jumlah baris, dan lembar dengan data run."""
    wb = load_workbook(path, read_only=True, data_only=False)
    try:
        if not include_administration:
            proof = read_workbook_proof(wb)
            if proof is None or proof != workbook_proof(run):
                raise ValueError('Workbook scope/PDF proof differs from selected records')
            return set(wb.sheetnames)
        scope = summary_scope(wb)
        checks = (
            (scope['npwp'] == run['npwp'], 'NPWP mismatch in output'),
            (scope['year'] == run['year'], 'Tax year mismatch in output'),
            (scope['year_basis'] == run['year_basis'], 'Year basis mismatch in output'),
            (scope['complete'] == run['complete'], 'Incorrect completion status'),
            (scope['record_count'] == len(run['records']), 'Excel scope count mismatch'),
            (wb['Daftar SPT'].max_row == 4 + len(run['records']), 'Excel index count mismatch'),
            (len(wb.sheetnames) == (3 + sum(len(record_sheet_titles(i, r)) for i, r in enumerate(run['records'], 1)) if include_details else 3),
             'Incorrect worksheet count'),
        )
        for valid, message in checks:
            if not valid:
                raise ValueError(message)
        return set(wb.sheetnames)
    finally:
        wb.close()


def output_path(folder, name):
    """Tolak alias Windows dan komponen reparse sebelum membaca atau mengganti hasil."""
    if (not isinstance(name, str) or not name or '\\' in name or ':' in name
            or any(part in ('', '.', '..') or part.endswith((' ', '.')) for part in name.split('/'))
            or Path(name).is_absolute()):
        raise ValueError('Invalid workbook filename')
    for part in name.split('/'):
        reject_windows_device_component(part)
    root = Path(folder).absolute()
    path = root / name
    for component in [root, *[root.joinpath(*name.split('/')[:i]) for i in range(1, len(name.split('/'))+1)]]:
        if component.exists() or component.is_symlink():
            if component.is_symlink() or getattr(component.lstat(), 'st_file_attributes', 0) & 1024:
                raise ValueError('Invalid source workbook path: symbolic link or reparse point')
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError('Invalid source workbook path')
    return path


def workbook_files(folder, exclude=None):
    folder = Path(folder).absolute()
    # Normalisasi hanya pembanding; path yang dibaca tetap mempertahankan symlink/"..".
    exclude = Path(os.path.abspath(exclude)) if exclude is not None else None
    found = set()
    stack = [folder]
    while stack:
        current = stack.pop()
        for entry in os.scandir(current):
            path = Path(entry.path)
            if exclude is not None and Path(os.path.abspath(path)) == exclude:
                continue
            if entry.is_symlink() or getattr(entry.stat(follow_symlinks=False), 'st_file_attributes', 0) & 1024:
                raise ValueError('Invalid source workbook path: reparse point')
            if entry.is_dir(follow_symlinks=False):
                if current == folder and unified_year_folder(folder) and separate_output_child(entry.name):
                    continue
                stack.append(path)
            elif path.suffix.casefold() == '.xlsx':
                found.add(path.relative_to(folder).as_posix())
    return found


def _legacy_resume_proof(workbook, run):
    """Read the old administrative layout without inventing form or PDF metadata."""
    if not {'Ringkasan', 'Daftar SPT', 'Audit'}.issubset(workbook.sheetnames):
        raise ValueError('Retained workbook has no supported scope proof')
    scope = summary_scope(workbook)
    if any(scope[key] != run[key] for key in ('npwp', 'year', 'year_basis')):
        raise ValueError('Retained workbook scope/NPWP cannot authorize global index')
    rows = list(workbook['Daftar SPT'].iter_rows(min_row=5, max_col=11))
    forms = [s for s in workbook.sheetnames if s not in {'Ringkasan', 'Daftar SPT', 'Audit'}]
    locations = {"#'" + s.replace("'", "''") + "'!A1": index for index, s in enumerate(forms)}
    starts = []
    for row in rows:
        link = row[0].hyperlink
        if not link or link.target not in locations or row[8].value not in ('OK', 'PARTIAL'):
            raise ValueError('Retained legacy first-form link or capture status cannot be verified')
        starts.append(locations[link.target])
    if (not starts or starts[0] != 0 or starts != sorted(set(starts))
            or scope['record_count'] != len(rows)):
        raise ValueError('Retained legacy index count/order cannot be verified')
    records = []
    for row, first, end in zip(rows, starts, starts[1:] + [len(forms)]):
        records.append({'meta': {'Jenis Pajak': row[1].value, 'Masa Pajak': row[3].value,
                                 'Model SPT': row[4].value},
                        'capture_complete': row[8].value == 'OK',
                        'source_status': row[5].value or '',
                        'sections': [{'name': name} for name in forms[first:end]]})
    return {'npwp': run['npwp'], 'year': run['year'], 'year_basis': run['year_basis'],
            'records': records, 'complete': scope['complete']}


def folder_resume_run(run, folder):
    """Extend the index from verified retained form proofs, never inferred records."""
    selected = set(workbook_groups(run)) | {'resume.xlsx'}
    if mpn_filename(run) is not None:
        selected.add(mpn_filename(run))
    retained = sorted(workbook_files(folder) - selected)
    if not retained:
        return run
    combined = {**run, 'records': list(run['records']), 'complete': run['complete'],
                'scope_description': 'Indeks seluruh workbook terverifikasi dalam folder; mencakup hasil pengambilan sebelumnya.'}
    for name in retained:
        with output_path(folder, name).open('rb') as stream:
            wb = load_workbook(stream, data_only=False)
            try:
                mpn_proof = read_mpn_proof(wb)
                if mpn_proof is not None:
                    if (mpn_proof['scope'] != [run['npwp'], run['year'], run['year_basis']]
                            or name != f"MPN_{run['year']}.xlsx" or 'retained_mpn' in combined):
                        raise ValueError('Retained MPN scope/filename cannot authorize global index')
                    combined['retained_mpn'] = {'filename': name, 'status': mpn_proof['status'],
                                                'scope': mpn_proof['scope']}
                    combined['complete'] = combined['complete'] and mpn_proof['status'] == 'COMPLETE'
                    continue
                proof = read_workbook_proof(wb)
                if proof is None:
                    proof = _legacy_resume_proof(wb, run)
                if any(proof[k] != run[k] for k in ('npwp', 'year', 'year_basis')):
                    raise ValueError('Retained workbook scope cannot be verified for global index')
                if set(workbook_groups(proof)) != {name}:
                    raise ValueError('Retained workbook filename does not match its scope')
                combined['records'].extend(proof['records'])
                combined['complete'] = combined['complete'] and proof['complete']
            finally:
                wb.close()
    validate_export_run(combined)
    return combined


def write_folder_resume(run, existing, destination):
    combined = folder_resume_run(run, existing)
    targets = {}
    ordinals = {id(record): index for index, record in enumerate(combined['records'], 1)}
    selected_files = set(workbook_groups(run))
    for filename, records in workbook_groups(combined).items():
        selected = filename in selected_files
        title_plan = workbook_sheet_titles(records, presentation=selected)
        if not selected:
            # Rekaman lama mendeskripsikan sheet fisik yang sudah ada; aturan tampilan
            # baru tidak boleh mengubah target tautan pada workbook yang dipertahankan.
            retained = load_workbook(output_path(existing, filename), read_only=True)
            try:
                actual = set(retained.sheetnames)
                if read_workbook_proof(retained) is None:
                    actual -= {'Ringkasan', 'Daftar SPT', 'Audit'}
            finally:
                retained.close()
            if {title for titles in title_plan for title in titles} != actual:
                title_plan = workbook_sheet_titles(records, legacy=True, presentation=False)
            if {title for titles in title_plan for title in titles} != actual:
                raise ValueError('Retained workbook names differ from its physical proof')
        title_plan = checked_title_plan(records, title_plan, presentation=selected)
        for record, titles in zip(records, title_plan, strict=True):
            targets[ordinals[id(record)]] = (filename, titles[0])
    export_workbook(combined, destination, include_details=False, detail_targets=targets)
    verify_workbook(destination, combined, include_details=False)


def _verify_workbook_outputs(run, folder, *, allow_extra=False, staging=None):
    """Verifikasi set Excel dan tautan pembetulan, termasuk saat Python memakai -O.

    Pemeriksaan ini memakai exception eksplisit agar optimasi interpreter tidak
    menghilangkan syarat publikasi hasil CLI maupun desktop.
    """
    folder = Path(folder)
    if staging is not None:
        staging = Path(os.path.abspath(staging))
        if (staging.parent != Path(os.path.abspath(folder))
                or not staging.name.startswith('.spt-export-')
                or not staging.is_dir()
                or staging.is_symlink()
                or getattr(staging.lstat(), 'st_file_attributes', 0) & 1024):
            raise ValueError('Invalid publication staging exclusion')
    validate_export_run(run)
    grouped = workbook_groups(run)
    selected_files = set(grouped)
    expected = {'resume.xlsx', *grouped}
    mpn_name = mpn_filename(run)
    if mpn_name is not None:
        expected.add(mpn_name)
    declared = run.get('output_files', list(expected))
    if (not isinstance(declared, list) or
            any(not isinstance(n, str) or not n.endswith('.xlsx') for n in declared)):
        raise ValueError('Invalid workbook filename declaration')
    if len(declared) != len(set(declared)) or set(declared) != expected:
        raise ValueError('Workbook filename/count mismatch')
    for name in declared:
        output_path(folder, name)
    actual = workbook_files(folder, exclude=staging)
    if (not allow_extra and actual != expected) or not expected.issubset(actual):
        raise ValueError('Workbook file set differs from the selected scope')
    if any((folder / name).is_symlink() or not (folder / name).is_file() for name in expected):
        raise ValueError('Invalid source workbook path')
    index_run = folder_resume_run(run, folder) if allow_extra else run
    verify_workbook(folder / 'resume.xlsx', index_run, include_details=False)
    sheet_names = {
        filename: verify_workbook(folder / filename, {**run, 'records': records}, include_administration=False)
        for filename, records in grouped.items()
    }
    if mpn_name is not None:
        verify_mpn_workbook(run, output_path(folder, mpn_name))
    grouped = workbook_groups(index_run)
    for filename in grouped.keys() - sheet_names.keys():
        wb = load_workbook(output_path(folder, filename), read_only=True)
        try:
            sheet_names[filename] = set(wb.sheetnames)
            if read_workbook_proof(wb) is None:
                sheet_names[filename] -= {'Ringkasan', 'Daftar SPT', 'Audit'}
        finally:
            wb.close()
    first_titles = {}
    for filename, records in grouped.items():
        selected = filename in selected_files
        titles = workbook_sheet_titles(records, presentation=selected)
        if {title for group in titles for title in group} != sheet_names[filename]:
            titles = workbook_sheet_titles(records, legacy=True, presentation=selected)
        if {title for group in titles for title in group} != sheet_names[filename]:
            raise ValueError('Workbook names do not match a supported physical form layout')
        first_titles.update({id(record): group[0] for record, group in zip(records, titles)})
    # Mode read-only openpyxl tidak menyediakan hyperlink; baca indeks secara normal.
    resume = load_workbook(folder / 'resume.xlsx')
    try:
        if read_resume_mpn(resume) != resume_mpn_declaration(index_run):
            raise ValueError('MPN resume declaration differs from its physical workbook')
        for ordinal, record in enumerate(index_run['records'], 1):
            link = resume['Daftar SPT'].cell(ordinal + 4, 1).hyperlink
            expected_file = next(name for name, records in grouped.items() if any(r is record for r in records))
            if not link or link.target != expected_file or not isinstance(link.location, str):
                raise ValueError('Missing or incorrect type-workbook link')
            linked_sheet = link.location.rsplit('!', 1)[0][1:-1].replace("''", "'")
            expected_sheet = first_titles[id(record)]
            expected_location = "'" + expected_sheet.replace("'", "''") + "'!A1"
            if linked_sheet not in sheet_names[expected_file] or link.location != expected_location:
                raise ValueError('Resume links to an incorrect detail sheet or amendment')
    finally:
        resume.close()


@diagnostics.traced('verify')
def verify_outputs(run, folder, *, allow_extra=False, staging=None):
    """Verify declared held PDF bytes as well as the existing workbook scope."""
    with pdf_custody(run, folder), json_custody(run, folder):
        _verify_workbook_outputs(run, folder, allow_extra=allow_extra, staging=staging)


def _check_output_scope(run, folder, staging=None):
    """Pastikan checkpoint dan header Excel lama membuktikan scope yang sama."""
    verify_existing_json(run, folder)
    scope_file = folder / 'run.json'
    if scope_file.is_symlink():
        raise FileExistsError('Output scope cannot be a symbolic link')
    previous = None
    if scope_file.exists():
        previous = coretax_run_json.load_run_json(scope_file)
        scope_keys = ('npwp', 'year', 'year_basis')
        if (not isinstance(previous, dict) or
                any(previous.get(key) != run.get(key) for key in scope_keys)):
            raise FileExistsError('Output scope differs from existing run.json; use a new output folder')
    expected = {'resume.xlsx', *workbook_groups(run)}
    if mpn_filename(run) is not None:
        expected.add(mpn_filename(run))
    folded = {name.casefold(): name for name in expected}
    for relative in workbook_files(folder, exclude=staging):
        path = output_path(folder, relative)
        if previous is None:
            raise FileExistsError('Existing workbook has no verified output scope; use a new output folder')
        if relative.casefold() in folded and relative != folded[relative.casefold()]:
            raise FileExistsError('Existing workbook filename collision; use a new output folder')
        if relative not in expected:
            raise FileExistsError('Existing workbooks differ from selected output scope; use a new output folder')
        if path.is_symlink() or not path.is_file():
            raise FileExistsError('Invalid existing workbook path; use a new output folder')
        # run.json juga menjadi checkpoint dan bisa lebih baru daripada set Excel.
        # Header Excel lama harus membuktikan scope secara independen.
        try:
            workbook = load_workbook(path, read_only=True)
            try:
                mpn_proof = read_mpn_proof(workbook)
                proof = None if mpn_proof is not None else read_workbook_proof(workbook)
                if mpn_proof is not None:
                    matches = (relative == f"MPN_{run['year']}.xlsx"
                               and mpn_proof['scope'] == [run['npwp'], run['year'], run['year_basis']])
                elif proof is not None:
                    matches = (all(proof[key] == run[key] for key in ('npwp', 'year', 'year_basis'))
                               and set(workbook_groups(proof)) == {relative})
                else:
                    scope = summary_scope(workbook)
                    matches = all(scope[key] == run[key] for key in ('npwp', 'year', 'year_basis'))
            finally:
                workbook.close()
        except Exception as error:
            raise FileExistsError('Existing workbook scope cannot be verified; use a new output folder') from error
        if not matches:
            raise FileExistsError('Existing workbook scope differs; use a new output folder')


def _verified_digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').digest()


def _publish_output(staging, folder, names, run, verified_digests):
    """Pulihkan penggantian terdahulu bila publikasi berkas berikutnya gagal.

    Backup membantu saat exception atau berkas dikunci Excel. Ini bukan jaminan
    transaksi atomik ketika proses dimatikan atau listrik padam.
    """
    # Bind the manifest and all published files to their verified staging bytes.
    if set(names) != set(verified_digests) or len(names) != len(verified_digests):
        raise ValueError('Published file digest declarations differ from the selected set')
    expected_manifest = coretax_run_json.run_json_sha256(run)
    if (verified_digests['run.json'] != expected_manifest
            or _verified_digest(staging / 'run.json') != expected_manifest):
        raise ValueError('Staged run.json differs from the verified export manifest')
    backup = staging / 'backup'
    backup.mkdir()
    for name in names:
        existing = output_path(folder, name)
        if existing.exists():
            (backup / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(existing, backup / name)
    attempted = []
    try:
        for name in names:
            target = output_path(folder, name)
            target.parent.mkdir(parents=True, exist_ok=True)
            attempted.append(name)
            if _verified_digest(staging / name) != verified_digests[name]:
                raise ValueError('Staged output bytes differ from the verified digest')
            (staging / name).replace(target)
            if _verified_digest(target) != verified_digests[name]:
                raise ValueError('Published output bytes differ from the verified digest')
        # Publication can change a staged workbook after its earlier check.
        # Revalidate the entire installed set while rollback backups still exist.
        verify_outputs(run, folder, staging=staging)
        if any(_verified_digest(folder / name) != verified_digests[name] for name in names):
            raise ValueError('Published output bytes differ from the verified digest')
        if _verified_digest(folder / 'run.json') != expected_manifest:
            raise ValueError('Published run.json differs from the verified export manifest')
    except BaseException as error:
        diagnostics.record('publish.rollback', phase='rollback', error=error, level='WARNING')
        try:
            for name in reversed(attempted):
                if (staging / name).exists():
                    continue  # Rename gagal sebelum memakai sumber dari staging.
                saved = backup / name
                if saved.exists():
                    saved.replace(folder / name)
                else:
                    (folder / name).unlink(missing_ok=True)
        except BaseException as recovery_error:
            # Kunci eksternal atau interupsi juga bisa menghalangi rollback.
            if isinstance(recovery_error, Exception):
                raise RuntimeError(f'Output rollback blocked; recovery files retained at {staging}') from recovery_error
            raise
        raise


@diagnostics.traced('export')
def save_output(run, folder, *, json_source=None):
    """Validasi, tulis ke staging, baca ulang, lalu publikasikan seluruh set."""
    folder = Path(folder)
    validate_export_run(run)
    folder.mkdir(parents=True, exist_ok=True)
    _check_output_scope(run, folder)
    staging = Path(tempfile.mkdtemp(prefix='.spt-export-', dir=folder))
    retain_recovery = False
    try:
        current = {**run, 'output_attachments': attachment_declarations(run),
                   'json_output_layout': JSON_OUTPUT_LAYOUT}
        current['output_json'] = json_output_names(current)
        evidence_source = Path(json_source) if json_source is not None else folder
        with mpn_custody(current, evidence_source), pdf_custody(current, folder) as (attachments, streams):
            # Unduhan sudah menempatkan PDF sumber privat. Tahan stream terverifikasi
            # selama publikasi workbook/checkpoint; ekspor ulang Excel tidak mengganti PDF.
            copy_held_pdfs(attachments, streams, staging)
            with json_custody(run, evidence_source,
                    published=json_source is not None and 'output_json' in run,
                    target_layout=JSON_OUTPUT_LAYOUT) as (json_items, json_streams):
                copy_held_json(json_items, json_streams, staging)
            current['template_mapping'] = []
            files = export_split_workbooks(current, staging, mapping_reports=current['template_mapping'])
            saved_run = {**current, 'output_files': list(files)}
            verify_outputs(saved_run, staging)
            names = [*current['output_json'], *files, 'run.json']
            verified_digests = {name: _verified_digest(staging / name) for name in names[:-1]}
            run_json = staging / 'run.json'
            with run_json.open('wb') as stream:
                coretax_run_json.write_run_json(stream, saved_run)
            verified_digests['run.json'] = _verified_digest(run_json)
            _check_output_scope(run, folder, staging)
            # Simpan staging/backup sejak publikasi dimulai agar interupsi atau
            # rollback yang terhalang tetap menyisakan bahan pemulihan.
            retain_recovery = True
            _publish_output(staging, folder, names, saved_run, verified_digests)
            retain_recovery = False
            run['output_files'] = list(files)
            run['output_attachments'] = current['output_attachments']
            run['output_json'] = current['output_json']
            run['json_output_layout'] = current['json_output_layout']
            run['template_mapping'] = current.get('template_mapping', [])
    finally:
        if not retain_recovery:
            shutil.rmtree(staging)
    return folder / 'resume.xlsx'


def validate_debug_endpoint(value):
    """Accept only an explicit loopback HTTP CDP origin with a fixed port."""
    message = '--reuse-browser requires a localhost HTTP origin with a port and no credentials, path or query'
    if not isinstance(value, str) or any(ord(c) <= 32 or ord(c) == 127 for c in value):
        raise ValueError(message)
    try:
        endpoint = urlparse(value)
        port = endpoint.port
    except ValueError as error:
        raise ValueError(message) from error
    if (endpoint.scheme != 'http' or
            endpoint.hostname not in ('127.0.0.1', 'localhost', '::1') or
            endpoint.username is not None or endpoint.password is not None or
            endpoint.path not in ('', '/') or endpoint.params or endpoint.query or endpoint.fragment or
            endpoint.netloc.endswith(':') or port is None or port == 0):
        raise ValueError(message)
    return value


def validate_cdp_profile(endpoint, profile):
    """Fail before connecting unless Chromium published an ephemeral port for this profile.

    DevToolsActivePort is a profile-to-port binding, not a cryptographic
    attestation against a malicious same-user local process.
    """
    validate_debug_endpoint(endpoint)
    original = Path(profile).expanduser()
    if original.is_symlink() or not original.is_dir():
        raise ValueError('CDP reuse requires an existing dedicated browser profile')
    profile = original.resolve()
    marker = profile / 'DevToolsActivePort'
    try:
        info = marker.lstat()
        if (not stat.S_ISREG(info.st_mode) or
                getattr(info, 'st_file_attributes', 0) & 1024 or
                not 1 <= info.st_size <= 512):
            raise ValueError('CDP profile marker is not a regular small file')
        lines = marker.read_text(encoding='ascii').splitlines()
    except (OSError, UnicodeError) as error:
        raise ValueError('CDP reuse requires a Chromium DevToolsActivePort profile marker') from error
    if (len(lines) != 2 or not lines[0].isdigit() or
            int(lines[0]) != urlparse(endpoint).port or
            not re.fullmatch(r'/devtools/browser/[A-Za-z0-9-]{8,128}', lines[1])):
        raise ValueError('CDP endpoint does not match the dedicated profile debugging port')
    return profile


def validate_cdp_browser(browser, profile):
    """Require command-line evidence of the chosen profile, not contexts[0] alone."""
    try:
        session = browser.new_browser_cdp_session()
        try:
            metadata = session.send('Browser.getBrowserCommandLine')
        finally:
            session.detach()
    except Exception as error:
        raise ValueError('CDP browser launch identity is unavailable; reuse refused') from error
    arguments = metadata.get('arguments') if isinstance(metadata, dict) else None
    if not isinstance(arguments, list) or not all(isinstance(item, str) for item in arguments):
        raise ValueError('CDP browser command-line evidence is missing')
    directories = [arg.split('=', 1)[1] for arg in arguments
                   if arg.startswith('--user-data-dir=')]
    if ('--remote-debugging-port=0' not in arguments or len(directories) != 1
            or '--user-data-dir' in arguments or
            not Path(directories[0]).is_absolute() or
            Path(directories[0]).resolve() != profile):
        raise ValueError('CDP browser was not launched with the selected dedicated profile and ephemeral port')
    contexts = browser.contexts
    if len(contexts) != 1:
        raise ValueError('CDP browser must expose exactly one unambiguous default context')
    return contexts[0]


def _cli_transport_failure(error):
    # Classify only the driver's first-line error signature. Never emit the
    # message, call log, URL, exception arguments or an arbitrary error code.
    if isinstance(error, PlaywrightTimeout):
        return 'timeout'
    if not isinstance(error, PlaywrightError):
        return 'unknown'
    first, _, _ = str(error).partition('\n')
    match = re.match(r'^(?:[A-Za-z_]+\.[A-Za-z_]+: )?net::(ERR_[A-Z0-9_]+)(?:\s|$)', first)
    code = match[1] if match else ''
    if code.startswith(('ERR_CERT_', 'ERR_SSL_', 'ERR_TLS_')):
        return 'tls'
    if code in ('ERR_NAME_NOT_RESOLVED', 'ERR_NAME_RESOLUTION_FAILED', 'ERR_DNS_TIMED_OUT'):
        return 'dns'
    if code in ('ERR_PROXY_CONNECTION_FAILED', 'ERR_TUNNEL_CONNECTION_FAILED',
                'ERR_NO_SUPPORTED_PROXIES', 'ERR_MANDATORY_PROXY_CONFIGURATION_FAILED'):
        return 'proxy'
    if code in ('ERR_CONNECTION_RESET', 'ERR_CONNECTION_REFUSED', 'ERR_CONNECTION_CLOSED',
                'ERR_CONNECTION_ABORTED', 'ERR_INTERNET_DISCONNECTED', 'ERR_NETWORK_CHANGED'):
        return 'connection'
    if code in ('ERR_TIMED_OUT', 'ERR_CONNECTION_TIMED_OUT'):
        return 'timeout'
    if code == 'ERR_ABORTED':
        return 'navigation_aborted'
    if re.match(r'^(?:Page\.goto: )?Navigation to "[^"\r\n]+" is interrupted by another navigation to "', first):
        return 'navigation_interrupted'
    if first.startswith('TargetClosedError:') or type(error).__name__ == 'TargetClosedError' or re.match(
            r'^(?:[A-Za-z_]+\.[A-Za-z_]+: )?Target page, context or browser has been closed', first):
        return 'context_closed'
    return 'unknown'


@contextmanager
def _cli_startup_phase(phase, **fields):
    with diagnostics.measure(phase, **fields) as timing:
        try:
            yield timing
        except Exception as error:
            timing['transport_failure'] = _cli_transport_failure(error)
            raise


def _cli_route(url):
    # Only fixed route classes; never record a URL or authentication query.
    if not trusted_origin(url):
        return 'other_origin'
    path = urlparse(url).path
    if path == urlparse(SEARCH_URL).path:
        return 'expected_search'
    if re.fullmatch(r'/returnsheets/[a-z]{2}(?:-[A-Z]{2})?/taxpayer-search/?', path):
        return 'other_search_locale'
    return 'other_coretax_route'


def _cli_search_route(page):
    return _cli_route(page.url)


def _cli_search_navigation(page, attempt, *, timeout=60000):
    with _cli_startup_phase('cli_navigation', cli_navigation_attempt=attempt) as timing:
        response = page.goto(SEARCH_URL, wait_until='domcontentloaded', timeout=timeout)
        if response is not None:
            timing['cli_http_status'] = response.status
        timing['cli_search_route'] = _cli_search_route(page)


def _cli_verify_search(page, timeout=None):
    with _cli_startup_phase('cli_search_readiness') as timing:
        timing['cli_search_route'] = _cli_search_route(page)
        if timeout is not None:
            timing['cli_search_control_visible'] = False
            page.locator('#ObjectPermitNumber').wait_for(state='visible', timeout=timeout)
        timing['cli_search_control_visible'] = True
        timing['cli_search_route'] = _cli_search_route(page)
        require_indonesian_search_route(page)


_CLI_POST_SIGNIN_MS = 45000
_CLI_REDIRECT_GRACE_MS = 15000


def _cli_remaining_ms(deadline):
    remaining = int((deadline - time.monotonic()) * 1000)
    if remaining <= 0:
        raise PlaywrightTimeout('Post-sign-in readiness deadline expired')
    return remaining


def _cli_wait_search_route(page, timeout):
    # Commit is sufficient to observe the route; the separate readiness
    # gate still requires the real search control and exact final route.
    page.wait_for_url(lambda url: _cli_route(url) in ('expected_search', 'other_search_locale'),
                      wait_until='commit', timeout=timeout)


def _cli_after_signin(page):
    deadline = time.monotonic() + _CLI_POST_SIGNIN_MS / 1000
    with _cli_startup_phase('cli_search_probe', cli_navigation_attempt='after_signin') as timing:
        route = _cli_search_route(page)
        if route not in ('expected_search', 'other_search_locale'):
            # Pump browser events instead of sleeping or racing the login
            # callback. Never actively navigate from an external origin.
            try:
                _cli_wait_search_route(page, min(_CLI_REDIRECT_GRACE_MS, _cli_remaining_ms(deadline)))
            except PlaywrightTimeout:
                pass  # A settled Coretax home may require one explicit navigation.
            route = _cli_search_route(page)
        timing['cli_search_route'] = route
        if route == 'other_search_locale':
            require_indonesian_search_route(page)
        if route == 'other_origin':
            raise PlaywrightTimeout('Sign-in redirect did not return to the authorized origin')
        timing['cli_post_signin_action'] = ('already_search' if route == 'expected_search' else 'navigate')
    if route != 'expected_search':
        try:
            _cli_search_navigation(page, 'after_signin', timeout=_cli_remaining_ms(deadline))
        except PlaywrightError as error:
            if _cli_transport_failure(error) != 'navigation_interrupted':
                raise
            # The competing navigation may still be committing. Wait once
            # within the same deadline, never issue a second goto.
            with _cli_startup_phase('cli_search_probe', cli_navigation_attempt='after_signin') as timing:
                _cli_wait_search_route(page, _cli_remaining_ms(deadline))
                timing['cli_search_route'] = _cli_search_route(page)
                require_indonesian_search_route(page)
                timing['cli_post_signin_action'] = 'redirect_collision'
            diagnostics.record('cli.post_signin_redirect', cli_navigation_attempt='after_signin',
                               cli_search_route='expected_search', cli_post_signin_action='redirect_collision')
    _cli_verify_search(page, timeout=_cli_remaining_ms(deadline))


def authenticate(page, noninteractive):
    _cli_search_navigation(page, 'initial')
    with _cli_startup_phase('cli_search_probe') as timing:
        visible = page.locator('#ObjectPermitNumber').is_visible()
        timing['cli_search_control_visible'] = visible
        timing['cli_search_route'] = _cli_search_route(page)
    if visible:
        _cli_verify_search(page)
        return
    with _cli_startup_phase('cli_authentication', cli_auth_mode='existing_session' if noninteractive else 'manual'):
        page.bring_to_front()
        if not noninteractive:
            print('\nSign in directly in the browser window. Complete password, CAPTCHA and MFA there.')
            print('Do not enter any password or verification code into this script.')
            input('After sign-in, press Enter here to continue: ')
    if not noninteractive:
        _cli_after_signin(page)
    else:
        _cli_verify_search(page, timeout=20000)


class _DetailSource(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        setattr(namespace, self.dest, values)
        namespace.detail_source_explicit = True


# Persisted single-type CLI scope key -> canonical inventory "Jenis Pajak".
# The spt-badan-only key is an existing run.json/resume contract; do not rename it.
CLI_TAX_SCOPES = {
    'spt-badan-only': 'PPh Badan',
    'spt-pph21-only': 'PPh Pasal 21/26',
    'spt-unifikasi-only': 'PPh Unifikasi',
    'spt-ppn-only': 'PPN',
}
# --spt-only choice -> persisted scope key.
SPT_ONLY_CHOICES = {
    'badan': 'spt-badan-only',
    'pph21': 'spt-pph21-only',
    'unifikasi': 'spt-unifikasi-only',
    'ppn': 'spt-ppn-only',
}


def parser():
    cli = argparse.ArgumentParser(description='Read-only authorized Coretax SPT export by exact NPWP and selected tax year.')
    cli.add_argument('--npwp', help='Exactly 16 digits; no normalization or separators')
    cli.add_argument('--year', help='Four-digit tax year')
    cli.add_argument('--year-basis', choices=['period', 'submission'], default='period', help='Default: tax period/year, not submission date')
    cli.add_argument('--output', type=Path, help='Output folder; default is a timestamped local folder')
    cli.add_argument('--resume', type=Path, help='Resume a previous output folder from verified checkpoints')
    cli.add_argument('--from-json', type=Path, help='Rebuild Excel offline from an existing run.json')
    cli.add_argument('--browser', choices=['msedge', 'chrome'], default='msedge')
    cli.add_argument('--profile', type=Path, default=BASE / 'browser-profile', help='Dedicated persistent profile, never your personal browser profile')
    cli.add_argument('--reuse-browser', metavar='HTTP_ORIGIN', help='Explicitly reuse a dedicated local Chromium profile launched with --remote-debugging-port=0')
    cli.add_argument('--non-interactive', action='store_true', help='Requires NPWP/year and an authenticated session; never prompts for credentials')
    cli.add_argument('--inventory-only', action='store_true', help='Capture SPT list only; output is explicitly PARTIAL for full-detail scope')
    cli.add_argument('--pilot-direct-pagination', action='store_true',
                     help='Compare direct submitted-list pages with a fresh, owned --inventory-only browser traversal')
    cli.add_argument('--direct-pagination-baseline', type=Path, metavar='INVENTORY_JSON',
                     help='Skip verified submitted-list pages using a private matching pilot inventory')
    cli.add_argument('--direct-concurrency', type=int, default=1, metavar='1..4',
                     help='Fetch up to N verified submitted-list tail pages concurrently in the page '
                          '(default 1 = sequential; applies with --direct-pagination-baseline)')
    spt_scope = cli.add_mutually_exclusive_group()
    spt_scope.add_argument('--spt-only', choices=tuple(SPT_ONLY_CHOICES),
                           help='Capture details for one SPT tax type only '
                                '(badan=PPh Badan, pph21=PPh Pasal 21/26, unifikasi=PPh Unifikasi, ppn=PPN); '
                                'skip MPN and persist exact selected IDs for resume. COMPLETE/PARTIAL applies '
                                'only to the selected tax type; a fully captured saved subset is COMPLETE.')
    spt_scope.add_argument('--spt-badan-only', action='store_true',
                           help='Deprecated alias for --spt-only badan; select only PPh Badan details and skip MPN')
    cli.add_argument('--detail-limit', type=int, help='Test-only detail limit; output stays PARTIAL if any return remains unexported')
    cli.set_defaults(detail_source_explicit=False)
    cli.add_argument('--detail-source', choices=['dom', 'json-first', 'json-only'], default='dom', action=_DetailSource,
                     help='DOM by default; json-first may fall back to DOM; json-only is strict and requires --spt-badan-only')
    cli.add_argument('--mpn-only', action='store_true',
                     help='Fresh owned-browser capture of MPN only by parent tax period; skip SPT inventory and details')
    year_scope = cli.add_mutually_exclusive_group()
    year_scope.add_argument('--mpn-scoped-only', action='store_true',
                            help='Opt-in native year inventory with independent complement/null guards')
    year_scope.add_argument('--mpn-all-years', action='store_true',
                            help='Explicit rollback to the ordinary all-years MPN acquisition')
    cli.add_argument('--mpn-coverage-probe', action='store_true',
                     help='Compare native PeriodCode complement/null coverage to a complete held all-years MPN baseline')
    cli.add_argument('--mpn-period-probe', action='store_true',
                     help='After COMPLETE MPN-only direct capture, compare read-only experimental period/50-row list queries; no production scope change')
    cli.add_argument('--mpn-direct-api', action='store_true',
                     help='Use owned Accounting API reads for MPN after verifying Search and the first Detail')
    cli.add_argument('--pilot-l3b-direct-api', action='store_true',
                     help='Retired DOM-only L3-B comparison pilot; rejected with migration guidance')
    cli.add_argument('--l3b-api-first', action='store_true',
                     help='Experimental Corporate direct acquisition (L3-B, L9, L10-A, L11-A) with whole-return DOM fallback')
    cli.add_argument('--masa-api-first', nargs='?', const='all',
                     choices=('ppn', 'unifikasi', 'pph21', 'all'), default=None,
                     help='Masa/PPh21 direct missing-page grid acquisition (ppn, unifikasi, pph21, or all) with whole-return DOM fallback; default all for fresh owned CLI --detail-source json-first (not with --spt-badan-only, --mpn-only, --inventory-only, --resume, --from-json, --reuse-browser or --reset-build-pins)')
    cli.add_argument('--no-masa-api-first', action='store_true',
                     help='Disable the default Masa/PPh21 direct missing-page grid acquisition for fresh owned CLI --detail-source json-first runs')
    cli.add_argument('--max-pages', type=int, default=1000, help='Safety cap per list/table; reaching it is reported as PARTIAL')
    cli.add_argument('--max-rps', type=float, default=0.0, metavar='RPS',
                     help='Optional shared ceiling for portal read requests per second; 0 disables the bucket')
    cli.add_argument('--reset-build-pins', action='store_true',
                     help='Delete the local build-pin overlay and exit; capture falls back to DOM until the next measurement')
    return cli


def _select_cli_tax_scope(inventory, folder, *, scope_key, detail_source):
    """Persist exactly one tax type's inventoried IDs before any detail View.

    Shared by the focused --spt-only / --spt-badan-only test scopes so the
    selection, checkpoint and resume contract are not duplicated per type.
    """
    tax_name = CLI_TAX_SCOPES[scope_key]
    from coretax_resume import persist_selection
    from spt_desktop.interaction import select_records

    ids = [
        record['record_id'] for record in inventory['records']
        if record.get('meta', {}).get('Jenis Pajak') == tax_name
    ]
    if not ids:
        raise RuntimeError(f'No inventoried {tax_name} returns; refusing other return details')
    scoped = select_records(inventory, ids)
    scoped['started_at'] = scoped.get('started_at') or datetime.now().astimezone().isoformat()
    scoped['cli_detail_scope'] = scope_key
    scoped['scope_description'] += f' CLI menangkap detail {tax_name} saja; MPN tidak diambil.'
    persist_selection(scoped, folder, detail_source=detail_source, cli_detail_scope=scope_key)
    _atomic_checkpoint(Path(folder) / 'run.json', scoped)
    return scoped




@contextmanager
def _cli_cleanup():
    """Close every owned resource without replacing an active error or Stop."""
    stack = ExitStack()
    failed = interrupted = False

    def register(callback, *args):
        def close():
            nonlocal failed, interrupted
            try:
                callback(*args)
            except KeyboardInterrupt as error:
                interrupted = True
                diagnostics.record('operation.cancelled', error=error, phase='cli', status='CANCELLED')
            except Exception as error:
                # Each external close is containment only; it cannot authorize
                # capture/publication or prevent the remaining owned cleanup.
                failed = True
                diagnostics.record('operation.failed', error=error, level='WARNING', phase='cli', status='ERROR')
        stack.callback(close)

    try:
        yield register
    finally:
        active_failure = sys.exception() is not None
        stack.close()
        if interrupted:
            raise KeyboardInterrupt('CLI interrupted during owned cleanup')
        if failed and not active_failure:
            raise RuntimeError('CLI owned resource cleanup failed')


def _close_cli_page(page):
    if not page.is_closed():
        page.close()


def _failed_cli_run(run, folder, *, interrupted=False, portal_blocked=False, language_mismatch=False,
                    session_expiring=False):
    """Preserve a validated PARTIAL checkpoint; never retry workbook export."""
    size_refused = False
    if run is not None:
        try:
            run['complete'] = False
            run.setdefault('errors', []).append({'object': 'Run', 'phase': 'mpn' if run.get('cli_detail_scope') == 'mpn-only' else 'details',
                'message': (('Interrupted. Start a fresh MPN-only capture; checkpoints retained.'
                             if run.get('cli_detail_scope') == 'mpn-only' else
                             'Interrupted. Resume this output folder to retry incomplete returns.')
                            if interrupted else 'Portal access blocked; checkpoints retained.'
                            if portal_blocked else 'Coretax session language unverified; checkpoints retained.'
                            if language_mismatch else 'Session expiring; log in again and resume with --resume.'
                            if session_expiring else 'Capture/export failed. Inspect diagnostics and original checkpoints.')})
            validate_export_run(run)
            _check_output_scope(run, folder)
            _atomic_checkpoint(folder / 'run.json', run)
        except KeyboardInterrupt as error:
            interrupted = True
            diagnostics.record('operation.cancelled', error=error, phase='cli', status='CANCELLED')
        except coretax_run_json.RunJsonTooLarge as error:
            # A deterministic size refusal is not a transient capture failure.
            # The atomic writer already preserved the last durable checkpoint.
            # Keep Stop/blocked precedence for the terminal result below.
            size_refused = True
            diagnostics.record('operation.failed', error=error, level='ERROR', phase='cli',
                               status='ERROR', reason='run_json_too_large')
            print(coretax_run_json.RUN_JSON_TOO_LARGE, file=sys.stderr)
        except Exception as error:
            # Best effort only. Invalid scope or failed storage preserves the
            # last durable bytes and the original terminal result.
            diagnostics.record('operation.failed', error=error, level='WARNING', phase='cli', status='PARTIAL')
            print('Checkpoint update unavailable; existing checkpoint files retained.', file=sys.stderr)
    if interrupted:
        print('Interrupted; existing checkpoints retained.', file=sys.stderr)
        return 130
    if portal_blocked:
        print(PortalAccessBlocked.public_message, file=sys.stderr)
        return 3
    if language_mismatch:
        print(CoretaxLanguageMismatch.public_message, file=sys.stderr)
        return 3
    if session_expiring:
        print(SessionExpiring.public_message, file=sys.stderr)
        return 3
    if size_refused:
        return 1
    print('BLOCKED: capture/export failed; inspect diagnostics and original checkpoints.', file=sys.stderr)
    return 1


def _resolve_masa_api_first(args):
    """Default direct Masa/PPh21 grids on for fresh owned CLI json-first runs."""
    if args.masa_api_first is not None:
        return args.masa_api_first
    if args.no_masa_api_first:
        return None
    if (args.detail_source == 'json-first'
            and not (args.spt_badan_only or args.mpn_only or args.inventory_only
                     or args.from_json or args.resume or args.reuse_browser
                     or args.reset_build_pins)):
        return 'all'
    return None


def _normalize_cli_arguments(cli, args):
    if args.pilot_l3b_direct_api:
        cli.error('--pilot-l3b-direct-api is retired; the DOM-only L3-B comparison pilot was removed. '
                  'Use --spt-badan-only --detail-source json-first --l3b-api-first for native API-first '
                  'acquisition (a different capture path, not an alias).')
    if args.masa_api_first is not None and args.no_masa_api_first:
        cli.error('--masa-api-first and --no-masa-api-first cannot be combined')
    # Normalize the legacy boolean alias into the single tax-scope selector.
    # The mutually exclusive group already rejects --spt-only together with --spt-badan-only.
    if args.spt_badan_only and not args.spt_only:
        args.spt_only = 'badan'
    args.tax_scope = SPT_ONLY_CHOICES[args.spt_only] if args.spt_only else None
    # Re-derive the Corporate-only boolean for the existing experimental gates.
    args.spt_badan_only = (args.spt_only == 'badan')
    if args.max_pages < 1 or args.detail_limit is not None and args.detail_limit < 1:
        cli.error('Page and detail limits must be positive')


def _validate_mpn_cli_flags(cli, args):
    if args.mpn_coverage_probe and (not args.mpn_only or not args.mpn_direct_api
                                    or args.mpn_scoped_only or args.mpn_period_probe):
        cli.error('--mpn-coverage-probe requires --mpn-only --mpn-direct-api and an all-years baseline')
    if args.mpn_scoped_only and (not args.mpn_direct_api or args.mpn_period_probe):
        cli.error('--mpn-scoped-only requires --mpn-direct-api without --mpn-period-probe')
    if args.mpn_all_years and not args.mpn_direct_api:
        cli.error('--mpn-all-years requires --mpn-direct-api')
    if args.mpn_period_probe and not (args.mpn_only and args.mpn_direct_api):
        cli.error('--mpn-period-probe requires --mpn-only --mpn-direct-api')
    if args.mpn_only and (
            args.year_basis != 'period' or args.inventory_only or args.tax_scope is not None
            or args.detail_limit is not None or args.detail_source == 'json-only'
            or args.from_json or args.resume or args.reuse_browser or args.reset_build_pins
            or args.pilot_direct_pagination or args.direct_pagination_baseline
            or args.masa_api_first):
        cli.error('--mpn-only requires a fresh owned-browser MPN run by tax period, without SPT options')
    if args.mpn_direct_api and (
            args.inventory_only or args.tax_scope is not None or args.from_json
            or args.resume or args.reuse_browser or args.reset_build_pins):
        cli.error('--mpn-direct-api requires a fresh live run including MPN with an owned browser')


def _validate_cli_mode_flags(cli, args):
    if args.tax_scope is not None and (args.from_json or args.inventory_only):
        cli.error('--spt-only/--spt-badan-only applies to live detail capture, not offline or inventory-only mode')
    if args.detail_source == 'json-only' and not (args.spt_badan_only or args.from_json):
        cli.error('--detail-source json-only requires --spt-badan-only for live capture')
    if args.pilot_direct_pagination and (
            not args.inventory_only or args.from_json or args.resume or args.reuse_browser or args.reset_build_pins):
        cli.error('--pilot-direct-pagination requires a fresh --inventory-only run with an owned browser')
    if args.direct_pagination_baseline and (
            args.pilot_direct_pagination or args.from_json or args.resume or args.reuse_browser or args.reset_build_pins):
        cli.error('--direct-pagination-baseline requires a fresh run with an owned browser')
    if not 1 <= args.direct_concurrency <= 4:
        cli.error('--direct-concurrency must be between 1 and 4')
    if args.l3b_api_first and (
            args.detail_source != 'json-first' or not args.spt_badan_only or args.inventory_only
            or args.from_json or args.resume or args.reuse_browser or args.reset_build_pins):
        cli.error('--l3b-api-first requires fresh --spt-badan-only --detail-source json-first with an owned browser')
    if args.masa_api_first and (
            args.detail_source != 'json-first' or args.spt_badan_only or args.inventory_only
            or args.from_json or args.resume or args.reuse_browser or args.reset_build_pins):
        cli.error('--masa-api-first requires fresh --detail-source json-first without --spt-badan-only or --mpn-only and with an owned browser')


def _run_from_json(cli, args):
    try:
        run = coretax_run_json.load_run_json(args.from_json)
    except coretax_run_json.RunJsonTooLarge as error:
        diagnostics.record('operation.failed', error=error, level='ERROR', phase='cli',
                           status='ERROR', reason='run_json_too_large')
        print(coretax_run_json.RUN_JSON_TOO_LARGE, file=sys.stderr)
        return 1
    except (OSError, ValueError) as error:
        cli.error(str(error))
    validate_scope(run['npwp'], run['year'])
    folder = args.output or args.from_json.parent
    try:
        path = save_output(run, folder, json_source=args.from_json.parent)
    except coretax_run_json.RunJsonTooLarge as error:
        diagnostics.record('operation.failed', error=error, level='ERROR', phase='cli',
                           status='ERROR', reason='run_json_too_large')
        print(coretax_run_json.RUN_JSON_TOO_LARGE, file=sys.stderr)
        return 1
    print(f'Resume rebuilt and verified: {_console_text(path.resolve(), run["npwp"])}')
    print('SPT files: ' + ', '.join(_console_text(name, run['npwp'])
                                    for name in run['output_files'] if name != 'resume.xlsx'))
    return 0 if run.get('complete') else 2


def _load_resume_run(cli, args):
    from coretax_resume import load_resume_inventory
    folder = args.resume.absolute()
    try:
        run, detail_source = load_resume_inventory(folder,
            detail_source=args.detail_source if args.detail_source_explicit else None)
    except (OSError, ValueError) as error:
        cli.error(str(error))
    return run, detail_source, folder


def _read_resume_prior_aggregate(cli, folder):
    prior = folder / 'run.json'
    prior_run = {}
    aggregate_unreadable = False
    if prior.exists():
        try:
            prior_run = coretax_run_json.load_run_json(prior)
        except coretax_run_json.RunJsonTooLarge as error:
            cli.error(str(error))
        except (OSError, ValueError):
            prior_run = {}
            aggregate_unreadable = True
        else:
            if not isinstance(prior_run, dict):
                prior_run = {}
                aggregate_unreadable = True
    return prior_run, aggregate_unreadable


def _resume_persisted_scope(cli, run, folder):
    selection_scope = run.get('cli_detail_scope')
    # An explicitly present but unknown/unsupported manifest scope is invalid
    # evidence, not an unscoped run. An absent key is the legacy/desktop shape.
    if (isinstance(selection_scope, str) and selection_scope
            and selection_scope not in CLI_TAX_SCOPES):
        cli.error(f'Unknown persisted CLI scope {selection_scope!r}; resume refused')
    prior_run, aggregate_unreadable = _read_resume_prior_aggregate(cli, folder)
    run_json_scope = prior_run.get('cli_detail_scope') if isinstance(prior_run, dict) else None
    selection_known = selection_scope in CLI_TAX_SCOPES
    # Legacy selection.json has no scope key, so run.json is the only evidence
    # distinguishing a scoped legacy checkpoint (e.g. old Badan) from an unscoped
    # desktop selection. If that existing aggregate is unreadable/malformed and the
    # hash-bound manifest does not itself prove the scope, fail closed before MPN.
    if aggregate_unreadable and not selection_known:
        cli.error('Cannot read the existing run.json resume aggregate; refusing to widen scope; '
                  'ensure the file is accessible and valid, or start a new output folder')
    scope_sources = []
    if selection_known:
        scope_sources.append(selection_scope)
    if run_json_scope in CLI_TAX_SCOPES:
        scope_sources.append(run_json_scope)
    if len(set(scope_sources)) > 1:
        cli.error('Saved selection and run.json scope disagree; resume refused')
    return scope_sources[0] if scope_sources else None


def _validate_resume_scope(cli, args, run, folder):
    if args.npwp is not None and args.npwp != run['npwp'] or args.year is not None and str(args.year) != str(run['year']):
        cli.error('Resume scope must match the checkpoint exactly')
    npwp, year = validate_scope(run['npwp'], run['year'])
    # A persisted single-type scope can only be continued with the same
    # explicit scope. The hash-bound selection manifest carries the scope
    # atomically with the selected IDs; run.json mirrors it once the aggregate
    # write lands. Reading both closes the crash window between those writes,
    # so a flag-less resume cannot widen a scoped subset into MPN collection.
    # Never broaden, switch type, or narrow at resume.
    requested_scope = args.tax_scope
    persisted_scope = _resume_persisted_scope(cli, run, folder)
    if requested_scope is None:
        if persisted_scope is not None:
            cli.error(f'This CLI run is {persisted_scope}; resume with the matching --spt-only type '
                      f'(or --spt-badan-only for badan)')
    else:
        if persisted_scope is not None and requested_scope != persisted_scope:
            cli.error(f'This CLI run is {persisted_scope}; cannot resume as {requested_scope}; '
                      f'do not widen, switch or narrow the saved scope')
        tax_name = CLI_TAX_SCOPES[requested_scope]
        if (not run.get('selection') or not run['records']
                or any(record.get('meta', {}).get('Jenis Pajak') != tax_name
                       for record in run['records'])):
            cli.error(f'{requested_scope} resume needs an exact saved {tax_name} selection; do not widen the scope')
        run['cli_detail_scope'] = requested_scope
        run['scope_description'] += f' CLI menangkap detail {tax_name} saja; MPN tidak diambil.'
    return npwp, year


def _prepare_fresh_run(cli, args):
    if args.non_interactive and (args.npwp is None or args.year is None):
        cli.error('--non-interactive requires --npwp and --year, or --resume')
    npwp = args.npwp if args.npwp is not None else input('NPWP (16 digits, no separators): ')
    entered_year = args.year if args.year is not None else input('Tax year (e.g. 2025): ')
    npwp, year = validate_scope(npwp, entered_year)
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    folder = (args.output or BASE / 'output' / f'{npwp}_{year}_{stamp}').resolve()
    run = None
    if args.mpn_only:
        try:
            folder.mkdir(parents=True, exist_ok=False)
        except FileExistsError:
            cli.error('--mpn-only requires a new output directory')
    return npwp, year, folder, run


def _validate_reused_browser(cli, args):
    if args.reuse_browser:
        try:
            return validate_cdp_profile(args.reuse_browser, args.profile)
        except ValueError as error:
            cli.error(str(error))
    return None


def _mpn_options(args):
    mpn_options = {'direct_api': True} if args.mpn_direct_api else {}
    if args.mpn_scoped_only:
        mpn_options['scoped_only'] = True
    return mpn_options


def _start_cli_browser(args, register, reused_profile):
    with _cli_startup_phase('cli_driver_startup'):
        manager = system_ca_manager(sync_playwright())
        # Initialization may acquire the transport before raising or Stop.
        # The contained callback also tolerates an uninitialized manager.
        register(manager.__exit__, None, None, None)
        playwright = manager.__enter__()
    with _cli_startup_phase('cli_browser_startup', browser=args.browser,
                            cli_browser_mode='reused' if args.reuse_browser else 'owned'):
        if args.reuse_browser:
            browser = playwright.chromium.connect_over_cdp(args.reuse_browser, timeout=20000)
            context = validate_cdp_browser(browser, reused_profile)
        else:
            owned_context = playwright.chromium.launch_persistent_context(str(args.profile.resolve()), channel=args.browser,
                headless=False, no_viewport=True, service_workers='block',
                chromium_sandbox=True,
                locale='id-ID', timezone_id='Asia/Jakarta',
                args=['--no-first-run', '--no-default-browser-check',
                      '--disable-blink-features=AutomationControlled'])
            register(owned_context.close)
            owned_context._spt_financial_route_policy = 'service_workers_blocked'
            context = owned_context
    with _cli_startup_phase('cli_page_startup'):
        work_page = context.new_page()
        register(_close_cli_page, work_page)
        work_page.set_viewport_size({'width': 1600, 'height': 1000})
    return work_page


def _bind_mpn_run(work_page, npwp, year):
    scope = bind_mpn_taxpayer(work_page, npwp, year)
    return {**scope, 'records': [], 'complete': True,
            'cli_detail_scope': 'mpn-only',
            'scope_description': 'Hanya pembayaran MPN pada tahun pajak pilihan. SPT tidak diambil.',
            'started_at': datetime.now().astimezone().isoformat()}


def _collect_mpn_only_run(args, work_page, run, folder):
    collect_mpn(work_page, run, folder, max_pages=args.max_pages,
                detail_source=args.detail_source, **_mpn_options(args))
    if args.mpn_period_probe and run['complete']:
        from coretax_mpn_period_probe import run_period_probe
        run_period_probe(work_page, run, folder, max_pages=args.max_pages)
    if args.mpn_coverage_probe and run['complete']:
        from coretax_mpn_period_probe import run_coverage_probe
        run_coverage_probe(work_page, run, folder, max_pages=args.max_pages)


def _collect_fresh_run(args, work_page, npwp, year, folder):
    pilot_options = {'direct_pagination_pilot': True} if args.pilot_direct_pagination else {}
    if args.direct_pagination_baseline:
        pilot_options['direct_pagination_baseline'] = args.direct_pagination_baseline
    if args.direct_concurrency != 1:
        pilot_options['direct_concurrency'] = args.direct_concurrency
    return collect_inventory(work_page, npwp, year, args.year_basis, folder, max_pages=args.max_pages,
                             **pilot_options)


def _select_fresh_scope(args, run, folder):
    if args.tax_scope is None:
        return run
    # Full submitted-list metadata is needed to identify the
    # type. Only the selected IDs can reach View; the persisted
    # scope key binds resume and prevents widening.
    return _select_cli_tax_scope(
        run, folder, scope_key=args.tax_scope,
        detail_source=args.detail_source)


def _capture_return_details(args, work_page, run, folder):
    run['started_at'] = run.get('started_at') or datetime.now().astimezone().isoformat()
    run['complete'] = False
    if args.inventory_only:
        run['errors'].append({'object': 'Scope', 'message': 'Inventory-only run. Return-detail content not captured.'})
    else:
        if args.tax_scope is None:
            require_mpn(run, args.detail_source)
        def progress(current_run, ordinal):
            if ordinal % 5 == 0:
                current_run['complete'] = False
                save_output(current_run, folder)
        detail_options = {}
        if args.l3b_api_first:
            detail_options['l3b_api_first'] = True
        if args.masa_api_first:
            detail_options['masa_api_first'] = args.masa_api_first
        collect_details(work_page, run, folder, max_pages=args.max_pages, detail_limit=args.detail_limit,
                        on_progress=progress, detail_source=args.detail_source,
                        **detail_options)
        if args.tax_scope is None:
            collect_mpn(work_page, run, folder, max_pages=args.max_pages,
                        detail_source=args.detail_source, **_mpn_options(args))
    return run


def _run_cli_capture(args, npwp, year, folder, run, reused_profile):
    start = time.monotonic()
    output_path = None
    try:
        with _cli_cleanup() as register:
            work_page = _start_cli_browser(args, register, reused_profile)
            with _cli_startup_phase('authentication'):
                authenticate(work_page, args.non_interactive)
            if args.mpn_only:
                run = _bind_mpn_run(work_page, npwp, year)
                _collect_mpn_only_run(args, work_page, run, folder)
            elif run is None:
                # Keep the acquired inventory assigned before scoped selection:
                # selection failure/Stop must still reach _failed_cli_run.
                run = _collect_fresh_run(args, work_page, npwp, year, folder)
                run = _select_fresh_scope(args, run, folder)
            if not args.mpn_only:
                run = _capture_return_details(args, work_page, run, folder)
            run['finished_at'] = datetime.now().astimezone().isoformat()
            run['duration_seconds'] = round(time.monotonic() - start, 2)
            output_path = save_output(run, folder)
    except CoretaxLanguageMismatch as error:
        diagnostics.record('operation.failed', error=error, level='WARNING', status='BLOCKED')
        return _failed_cli_run(run, folder, language_mismatch=True), None, None
    except PortalAccessBlocked as error:
        diagnostics.record('operation.failed', error=error, level='WARNING', status='BLOCKED')
        return _failed_cli_run(run, folder, portal_blocked=True), None, None
    except SessionExpiring as error:
        diagnostics.record('operation.failed', error=error, level='WARNING', status='BLOCKED')
        return _failed_cli_run(run, folder, session_expiring=True), None, None
    except KeyboardInterrupt as error:
        diagnostics.record('operation.cancelled', error=error, status='CANCELLED')
        return _failed_cli_run(run, folder, interrupted=True), None, None
    except coretax_run_json.RunJsonTooLarge as error:
        # Do not retry the aggregate write: its size is deterministic. Prior
        # durable checkpoints and any staged publication are already intact.
        diagnostics.record('operation.failed', error=error, level='ERROR',
                           status='ERROR', reason='run_json_too_large')
        print(coretax_run_json.RUN_JSON_TOO_LARGE, file=sys.stderr)
        return 1, None, None
    except Exception as error:
        diagnostics.record('operation.failed', error=error, level='ERROR', status='ERROR')
        return _failed_cli_run(run, folder), None, None
    return None, run, output_path


def _console_scope(npwp):
    """Return a non-identifying taxpayer reference for normal console output."""
    text = str(npwp)
    return '*' * len(text)


def _console_text(value, npwp):
    """Mask the taxpayer identifier in normal console path/name rendering."""
    if npwp is None:
        return str(value)
    return str(value).replace(str(npwp), _console_scope(npwp))


# Fixed vocabulary for the one-line drift report. Checkpoint reasons outside
# this set (the long tail of unsupported-metadata codes) are bucketed under
# the fixed 'unsupported_metadata' label so the console never emits arbitrary
# checkpoint strings.
_PATH_SUMMARY_SOURCES = frozenset({'json-direct', 'json', 'dom-fallback'})
_PATH_SUMMARY_DETAIL = frozenset({'json', 'dom', 'none'})
_PATH_SUMMARY_REASONS = frozenset({'exact_match', 'direct_api', 'dom_fallback', 'not_needed',
    'verified_submitted_metadata', 'unsupported_request_filter', 'period_catalog_unavailable',
    'unsupported_date_rendering', 'order_mismatch', 'identifier_mismatch'})


def _portal_path_count_source(used, raw_reason, count, fixed_reason):
    """Count one used_source, validating malformed checkpoint values."""
    # Malformed checkpoints can carry unhashable values; require a string
    # before frozenset membership or fixed_reason would raise TypeError.
    if type(used) is not str or used not in _PATH_SUMMARY_SOURCES:
        return
    reason = fixed_reason(raw_reason) if used == 'dom-fallback' else None
    count(used, reason)


def _portal_path_collect_audit(audit, count, fixed_reason):
    """Aggregate per-entry and per-page used_source counts from the audit list."""
    for entry in audit:
        if not isinstance(entry, dict):
            continue
        pages = entry.get('metadata_pages')
        if isinstance(pages, list):
            # Per-page evidence is authoritative: one record can mix paths.
            for page in pages:
                if not isinstance(page, dict):
                    continue
                _portal_path_count_source(
                    page.get('used_source'), page.get('reason'), count, fixed_reason)
            continue
        _portal_path_count_source(
            entry.get('used_source'), entry.get('fallback_reason'), count, fixed_reason)


def _portal_path_collect_records(records, count):
    """Count detail-source usage from run records."""
    if not isinstance(records, list):
        return
    for record in records:
        detail = record.get('detail_source') if isinstance(record, dict) else None
        used = detail.get('used') if isinstance(detail, dict) else None
        if type(used) is str and used in _PATH_SUMMARY_DETAIL:
            count('detail:' + used)


def _portal_path_summary(run):
    """One-line drift report (SCR-2): JSON/DOM usage and fallback gates per source."""
    audit = run.get('audit') if isinstance(run, dict) else None
    if not isinstance(audit, list):
        return None
    counts, reasons = {}, {}

    def count(name, reason=None):
        counts[name] = counts.get(name, 0) + 1
        if reason:
            key = name + ':' + reason
            reasons[key] = reasons.get(key, 0) + 1

    def fixed_reason(reason):
        # Malformed checkpoints can carry unhashable values; membership in a
        # frozenset would raise TypeError, so require a string first.
        if type(reason) is not str:
            return 'unsupported_metadata'
        return reason if reason in _PATH_SUMMARY_REASONS else 'unsupported_metadata'

    _portal_path_collect_audit(audit, count, fixed_reason)
    records = run.get('records') if isinstance(run, dict) else None
    _portal_path_collect_records(records, count)
    if not counts:
        return None
    parts = [name + '=' + str(total) for name, total in sorted(counts.items())]
    parts += [key + '=' + str(total) for key, total in sorted(reasons.items())]
    return ', '.join(parts)


def _print_cli_summary(args, run, output_path, folder):
    npwp = run.get('npwp')
    count = sum(r.get('capture_complete', False) for r in run['records'])
    if args.mpn_only:
        print(f"{'COMPLETE' if run['complete'] else 'PARTIAL'}: {run['mpn']['headers']} MPN parents, "
              f"{len(run['mpn']['rows'])} payment rows verified; SPT not requested")
    else:
        print(f"{'COMPLETE' if run['complete'] else 'PARTIAL'}: {count}/{len(run['records'])} return details verified")
    summary = _portal_path_summary(run)
    if summary:
        # Portal redeploys silently move pages to the DOM path; make that visible.
        print('Portal path summary: ' + summary)
    print(f'Resume Excel: {_console_text(output_path.resolve(), npwp)}')
    print(('MPN files: ' if args.mpn_only else 'SPT files: ')
          + ', '.join(_console_text(name, npwp) for name in run['output_files'] if name != 'resume.xlsx'))
    print(f'Checkpoints: {_console_text(folder, npwp)}')
    print(f"Duration: {run['duration_seconds']} seconds")


def _main(argv=None):
    cli = parser()
    args = cli.parse_args(argv)
    _normalize_cli_arguments(cli, args)
    _validate_mpn_cli_flags(cli, args)
    _validate_cli_mode_flags(cli, args)
    args.masa_api_first = _resolve_masa_api_first(args)
    if args.reset_build_pins:
        # An explicit operator reset, never an implicit one: the overlay is the
        # only record of an auto-admitted build, so dropping it must be visible.
        from coretax_build_pins import clear_local_pins
        clear_local_pins()
        print('Local build-pin overlay removed; capture falls back to DOM until the next measurement.')
        return 0
    diagnostics.record('operation.started', operation='offline' if args.from_json else 'resume' if args.resume else 'export')
    if getattr(args, 'max_rps', 0.0):
        from coretax_portal_request import configure_max_rps
        try:
            configure_max_rps(args.max_rps)
        except ValueError as error:
            cli.error(str(error))
        print(f'Portal read-rate ceiling: {args.max_rps:g} requests/second.')
    if args.from_json:
        return _run_from_json(cli, args)
    if args.resume:
        run, args.detail_source, folder = _load_resume_run(cli, args)
        npwp, year = _validate_resume_scope(cli, args, run, folder)
    else:
        npwp, year, folder, run = _prepare_fresh_run(cli, args)
    # Keep the default console summary non-identifying; the scope stays in
    # the private run/output artifacts rather than in captured stdout.
    print(f'Scope: NPWP {_console_scope(npwp)} | year {year} | basis {run["year_basis"] if run else args.year_basis}')
    print('READ-ONLY: no submission, cancellation, PDF-generation or email actions.')
    reused_profile = _validate_reused_browser(cli, args)
    exit_code, run, output_path = _run_cli_capture(args, npwp, year, folder, run, reused_profile)
    if exit_code is not None:
        return exit_code
    _print_cli_summary(args, run, output_path, folder)
    return 0 if run['complete'] else 2

def main(argv=None):
    with diagnostics.session(diagnostics.default_root(), 'cli'):
        try:
            code = _main(argv)
        except BaseException as error:
            diagnostics.record('operation.cancelled' if isinstance(error, KeyboardInterrupt) else 'operation.failed',
                               error=error, level='ERROR')
            raise
        diagnostics.record('operation.finished', exit_code=code,
                           status={0:'COMPLETE', 2:'PARTIAL', 3:'BLOCKED', 130:'CANCELLED'}.get(code, 'ERROR'))
        return code


if __name__ == '__main__':
    raise SystemExit(main())
