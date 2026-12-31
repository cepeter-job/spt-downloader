"""Job-bound consent; private return identifiers never travel on stdout/stdin."""
from copy import deepcopy
from datetime import datetime
import json
import os
from pathlib import Path
import re
import stat
import threading
import time
from unicodedata import category
import uuid

from . import diagnostics
from .kkp_plan import CASE_PATH as KKP_CASE_PATH, GUID, ORIGIN as CORETAX_ORIGIN


class ConsentTimeout(TimeoutError):
    """Operator did not consent in time; never infer approval from a timeout."""

    def __init__(self, kind):
        self.kind = kind
        super().__init__('User confirmation deadline expired; no automatic consent')


MAX_MESSAGE_BYTES = 16 * 1024 * 1024
START_FRAME_LIMIT = 32768
MY_CASE_PAGE_LIMIT = 50
MY_CASE_PAGE_SIZE = 10
AUDIT_PROGRAM_CASE_PATH = '/case-management/id-ID/case-routing/'
AUDIT_PROGRAM_CASE_STEP = 'Create Audit Program'
MY_CASE_PICKER_ROUTES = {
    'audit_program': CORETAX_ORIGIN + AUDIT_PROGRAM_CASE_PATH,
    'kkp': CORETAX_ORIGIN + KKP_CASE_PATH,
}
REQUEST_OPERATIONS = {'selection': ('export',), 'overwrite': ('export', 'faktur', 'kkp_ews'),
                      'upload': ('kkp_ews_upload',), 'case': ('kkp_ews', 'kkp_ews_upload'),
                      'kkp': ('kkp',),
                      'audit_program': ('audit_program',),
                      'audit_program_save': ('audit_program',),
                      'audit_program_upload': ('audit_program',)}
_REQUEST_MESSAGES = {
    'selection': 'Pilih SPT yang akan disedot.',
    'overwrite': 'Hasil sebelumnya ditemukan; konfirmasi penggantian berkas.',
    'upload': 'Konfirmasi unggahan KKP EWS.',
    'case': 'Pilih kasus EWS dari daftar My Task.',
    'kkp': 'Tinjau pilihan dan pratinjau Kertas Kerja.',
    'audit_program': 'Data Program Pemeriksaan dari Coretax siap dimuat ke editor.',
    'audit_program_save': 'Konfirmasi posting Program Pemeriksaan ke Coretax.',
    'audit_program_upload': 'Konfirmasi unggah Lampiran Program Pemeriksaan ke Coretax.',
}


def replacement_consent(requests, percent):
    """Ask the operator to approve replacing an existing complete tool result."""
    def confirm(folder, files):
        reply = requests.request('overwrite', {'files': [str(name) for name in files],
                                               'folder': str(folder)}, percent())
        if (not isinstance(reply, dict) or set(reply) != {'overwrite'}
                or type(reply['overwrite']) is not bool):
            raise ValueError('Invalid overwrite response')
        return reply['overwrite']
    return confirm


def select_records(run, selected_ids):
    records = run.get('records')
    if not isinstance(records, list):
        raise ValueError('Invalid inventory records')
    identifiers = []
    for record in records:
        identifier = record.get('record_id') if isinstance(record, dict) else None
        if not isinstance(identifier, str) or not identifier or len(identifier) > 512:
            raise ValueError('Invalid inventory identifier')
        identifiers.append(identifier)
    if len(identifiers) != len(set(identifiers)):
        raise ValueError('Duplicate inventory identifiers')
    if (not isinstance(selected_ids, list) or not selected_ids
            or any(not isinstance(item, str) for item in selected_ids)
            or len(selected_ids) != len(set(selected_ids))
            or not set(selected_ids).issubset(identifiers)):
        raise ValueError('Select distinct identifiers from the observed inventory')
    selected = deepcopy(run)
    chosen = set(selected_ids)
    selected['records'] = [record for record in selected['records'] if record['record_id'] in chosen]
    selected['selection'] = {'inventory_count': len(records),
                             'selected_ids': [record['record_id'] for record in selected['records']]}
    selected['scope_description'] = f"Pilihan pengguna: {len(chosen)} dari {len(records)} SPT teramati."
    if run.get('scope_description'):
        selected['scope_description'] += ' ' + run['scope_description']
    # Details must establish completeness again for this explicitly declared subset.
    selected['complete'] = False
    selected.pop('output_files', None)
    return selected


def _message_path(folder, job_id, request_id, reply):
    if not isinstance(job_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', job_id):
        raise ValueError('Invalid job identifier')
    if not isinstance(request_id, str) or not re.fullmatch(r'[0-9a-f]{32}', request_id):
        raise ValueError('Invalid request identifier')
    folder = Path(folder).absolute()
    for part in (folder, *folder.parents):
        if part.is_symlink() or (part.exists() and getattr(part.lstat(), 'st_file_attributes', 0) & 1024):
            raise ValueError('Private job message path cannot use a reparse point')
    suffix = 'reply' if reply else 'request'
    path = folder / f'.interaction-{request_id}.{suffix}.json'
    if path.is_symlink() or (path.exists() and getattr(path.lstat(), 'st_file_attributes', 0) & 1024):
        raise ValueError('Private job message cannot use a reparse point')
    return path


def _write_message(folder, job_id, request_id, payload, reply=False):
    if not isinstance(payload, dict):
        raise ValueError('Invalid interaction payload')
    path = _message_path(folder, job_id, request_id, reply)
    data = json.dumps({'job_id': job_id, 'request_id': request_id, 'payload': payload}, ensure_ascii=False)
    if len(data.encode('utf-8')) > MAX_MESSAGE_BYTES:
        raise ValueError('Interaction payload is too large')
    path.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation prevents replay/second answers; the signal is sent only after close.
    with path.open('x', encoding='utf-8') as stream:
        stream.write(data)


def write_reply(folder, job_id, request_id, payload):
    _write_message(folder, job_id, request_id, payload, reply=True)


def read_message(folder, job_id, request_id, *, reply=False):
    path = _message_path(folder, job_id, request_id, reply)
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode) or before.st_size > MAX_MESSAGE_BYTES:
        raise ValueError('Invalid private job message size/type')
    with path.open('rb') as stream:
        opened = os.fstat(stream.fileno())
        # Windows Path.open has no no-follow flag: verify the handle before reading any bytes.
        if (not os.path.samestat(before, opened) or not stat.S_ISREG(opened.st_mode)
                or opened.st_size > MAX_MESSAGE_BYTES):
            raise ValueError('Private job message identity changed while opening')
        _message_path(folder, job_id, request_id, reply)
        data = stream.read(MAX_MESSAGE_BYTES + 1)
    if len(data) > MAX_MESSAGE_BYTES:
        raise ValueError('Interaction payload is too large')
    try:
        packet = json.loads(data)
    except (ValueError, UnicodeError) as error:
        raise ValueError('Invalid private job message') from error
    if (not isinstance(packet, dict) or set(packet) != {'job_id', 'request_id', 'payload'}
            or packet['job_id'] != job_id or packet['request_id'] != request_id
            or not isinstance(packet['payload'], dict)):
        raise ValueError('Interaction message is not bound to the requested job')
    return packet['payload']


def _valid_my_case_years(value):
    if not value:
        return True
    years = value.split(', ')
    return (len(years) == len(set(years))
            and all(re.fullmatch(r'(?:19|20)\d{2}', year) for year in years))


def _valid_my_case_text(value):
    return (isinstance(value, str) and len(value) <= 512
            and not any(category(char) in ('Cc', 'Cf', 'Cs') for char in value))


def _valid_my_case_display(name, year, number):
    return (all(map(_valid_my_case_text, (name, year, number)))
            and bool(name.strip() and number.strip()) and _valid_my_case_years(year))


def validate_my_case_row(row):
    if (not isinstance(row, list) or len(row) not in (5, 6)
            or not isinstance(row[0], str)
            or not re.fullmatch(r'[0-9]{16}', row[0])
            or not _valid_my_case_display(*row[1:4])
            or not _valid_my_case_text(row[4]) or not row[4].strip()):
        raise ValueError('Invalid case list row')
    if len(row) == 6:
        due_date = row[5]
        if not isinstance(due_date, str) or not re.fullmatch(
                r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}'
                r'(?:\.[0-9]{1,7})?(?:Z|[+-][0-9]{2}:[0-5][0-9])?', due_date):
            raise ValueError('Invalid case due date')
        try:
            datetime.fromisoformat(due_date)
        except ValueError:
            raise ValueError('Invalid case due date') from None


def _validate_case_picker_rows(rows, selection):
    route = re.compile(re.escape(MY_CASE_PICKER_ROUTES[selection]) + GUID)
    fields = {'url', 'taxpayer_name', 'tax_year', 'case_number'}
    if selection == 'audit_program':
        fields.add('npwp')
    for item in rows:
        if (not isinstance(item, dict)
                or set(item) != fields
                or not isinstance(item['url'], str)
                or not route.fullmatch(item['url'])
                or (selection == 'audit_program'
                    and (not isinstance(item['npwp'], str) or not re.fullmatch(r'[0-9]{16}', item['npwp'])))
                or not _valid_my_case_display(item['taxpayer_name'], item['tax_year'], item['case_number'])):
            raise ValueError('Invalid case picker row')
    if (len({item['url'] for item in rows}) != len(rows)
            or len({item['case_number'] for item in rows}) != len(rows)):
        raise ValueError('Duplicate case picker identity')


def validate_my_cases_result(result, *, selection=None):
    if (not isinstance(result, dict) or set(result) != {'partial', 'rows'}
            or type(result['partial']) is not bool
            or not isinstance(result['rows'], list)
            or len(result['rows']) > MY_CASE_PAGE_LIMIT * MY_CASE_PAGE_SIZE):
        raise ValueError('Invalid case list result')
    if selection is not None:
        _validate_case_picker_rows(result['rows'], selection)
        return
    for row in result['rows']:
        validate_my_case_row(row)
    if len({row[3] for row in result['rows']}) != len(result['rows']):
        raise ValueError('Duplicate case list identity')


def write_my_cases_result(folder, job_id, result, *, selection=None):
    validate_my_cases_result(result, selection=selection)
    _write_message(folder, job_id, job_id, result)


def consume_my_cases_result(folder, job_id, status, *, selection=None):
    path = _message_path(folder, job_id, job_id, False)
    try:
        if status in ('COMPLETE', 'PARTIAL'):
            result = read_message(folder, job_id, job_id)
            validate_my_cases_result(result, selection=selection)
            if result['partial'] != (status == 'PARTIAL'):
                raise ValueError('Case list result does not match worker exit status')
            return result
        return None
    finally:
        path.unlink(missing_ok=True)
        try:
            path.parent.rmdir()
        except OSError:
            pass


class Requests:
    def __init__(self, folder, job_id, emit, check_cancel):
        self.folder, self.job_id = Path(folder), job_id
        self.emit, self.check_cancel = emit, check_cancel
        self._ready = threading.Event()
        self._lock = threading.Lock()
        self._pending = None

    def respond(self, kind, request_id):
        with self._lock:
            if self._pending != (kind, request_id) or self._ready.is_set():
                return False
            self._ready.set()
            return True

    def request(self, kind, payload, percent, *, timeout=600):
        if kind not in REQUEST_OPERATIONS or type(percent) is not int or not 0 <= percent < 100:
            raise ValueError('Invalid interaction request')
        self.check_cancel()
        request_id = uuid.uuid4().hex
        _write_message(self.folder, self.job_id, request_id, payload)
        with self._lock:
            if self._pending is not None:
                raise RuntimeError('Another interaction is pending')
            self._ready.clear()
            self._pending = (kind, request_id)
        try:
            self.emit({'job_id': self.job_id, 'type': kind + '_required', 'request_id': request_id,
                       'stage': kind, 'percent': percent,
                       'message': _REQUEST_MESSAGES[kind]})
            deadline = time.monotonic() + timeout
            while not self._ready.wait(min(0.1, max(0, deadline - time.monotonic()))):
                self.check_cancel()
                if time.monotonic() >= deadline:
                    raise ConsentTimeout(kind)
            self.check_cancel()
            if time.monotonic() >= deadline:
                raise ConsentTimeout(kind)
            reply = read_message(self.folder, self.job_id, request_id, reply=True)
            # A ready signal is not proof of timely consent; file reads can also
            # overlap Stop or outlast the confirmation deadline.
            self.check_cancel()
            if time.monotonic() >= deadline:
                raise ConsentTimeout(kind)
            return reply
        except ConsentTimeout:
            # The missing/late reply must remain a hard, non-approving gate.
            diagnostics.record('consent.timeout', level='WARNING', kind=kind,
                               stage=kind, status='BLOCKED')
            raise
        finally:
            with self._lock:
                self._pending = None
            if kind in ('kkp', 'upload', 'case', 'audit_program', 'audit_program_save',
                        'audit_program_upload'):
                for is_reply in (False, True):
                    try:
                        _message_path(self.folder, self.job_id, request_id, is_reply).unlink(missing_ok=True)
                    except (OSError, ValueError):
                        # Leave inaccessible or rejected paths untouched and
                        # preserve the request's original outcome.
                        pass
