"""Read-only resume.xlsx index reader for the Audit Program suggest action.

The GUI process is stdlib/Tk-only and must never import openpyxl (desktop
boundary), so the resume parsing lives in this worker-side module and runs
only inside the owned worker process. The reader never accepts an arbitrary
path: the workbook location is derived from the operator scope, its
administrative layout must prove the requested NPWP/year, and the parsed
index rows stream to the controller in bounded chunks. This mode is strictly
read-only: no browser, no Coretax access and no writes.
"""
import re

from openpyxl import load_workbook
from coretax_browser import CaptureCancelled
from coretax_resume_layout import summary_scope
from . import diagnostics
from .output_windows import locked_file
from .paths import downloads_folder

CHUNK_ROWS = 100
MAX_ROWS = 5000
_PERIOD = re.compile(r'([0-9]{4})-(0[1-9]|1[0-2])')


def _valid_scope(npwp, year):
    return (isinstance(npwp, str) and bool(re.fullmatch(r'[0-9]{16}', npwp))
            and isinstance(year, str) and bool(re.fullmatch(r'[0-9]{4}', year))
            and 1900 <= int(year) <= 2100)


def resolve_resume_path(npwp, year):
    """Locate Downloads/<16-digit npwp> - */<year>/resume.xlsx.

    Refuse a missing or ambiguous taxpayer directory and a missing workbook
    instead of guessing which capture the operator meant.
    """
    if not _valid_scope(npwp, year):
        raise ValueError('Lingkup resume tidak valid.')
    matches = [entry for entry in downloads_folder().iterdir()
               if entry.is_dir() and re.fullmatch(re.escape(npwp) + r' - .+', entry.name)]
    if len(matches) != 1:
        raise ValueError('Folder wajib pajak tidak ditemukan atau ambigu di Downloads.')
    path = matches[0] / year / 'resume.xlsx'
    if not path.is_file():
        raise ValueError('resume.xlsx tidak ditemukan pada folder tahun pajak tersebut.')
    return path


def _resume_rows(workbook):
    """Parse verified 'Daftar SPT' index rows into advisory suggestion rows.

    Row columns follow the approved layout: row[1] Jenis Pajak, row[3] Masa
    Pajak, row[4] Model SPT. Rows without usable tax text are skipped; a masa
    outside ``YYYY-MM`` is omitted and the advisory layer ignores it.
    """
    rows = []
    for row in workbook['Daftar SPT'].iter_rows(min_row=5, max_col=11):
        tax = row[1].value
        if not isinstance(tax, str) or not tax.strip():
            continue
        entry = {'tax': tax.strip()}
        period = row[3].value
        if isinstance(period, str) and _PERIOD.fullmatch(period.strip()):
            entry['period'] = period.strip()
        model = row[4].value
        if isinstance(model, str) and 'Pembetulan' in model:
            entry['amendment'] = True
        rows.append(entry)
    return rows


def _read_verified_rows(npwp, year):
    """Prove the workbook scope, then parse its bounded index rows."""
    path = resolve_resume_path(npwp, year)
    with locked_file(path) as stream:
        workbook = load_workbook(stream, read_only=True)
        try:
            scope = summary_scope(workbook)
            if scope['npwp'] != npwp or scope['year'] != int(year):
                raise ValueError('Lingkup resume.xlsx tidak cocok dengan NPWP/tahun yang diminta.')
            if scope['record_count'] > MAX_ROWS:
                raise ValueError('Jumlah baris resume melebihi batas yang didukung.')
            return _resume_rows(workbook)
        finally:
            workbook.close()


def _terminal(emit, job_id, status, message):
    emit({'job_id': job_id, 'type': 'terminal', 'stage': 'audit_program',
          'percent': 100 if status == 'COMPLETE' else 0,
          'status': status, 'output': None, 'message': message})


def _emit_rows(job_id, rows, emit, check_cancel):
    for start in range(0, len(rows), CHUNK_ROWS):
        check_cancel()
        emit({'job_id': job_id, 'type': 'resume_rows', 'stage': 'audit_program',
              'rows': rows[start:start + CHUNK_ROWS]})


def run_resume_reader(npwp, year, job_id, emit, check_cancel):
    """Run one read-only resume read and emit its bounded terminal protocol.

    Locate the scope-derived resume.xlsx, verify its administrative layout
    against the requested NPWP/year, stream parsed index rows in chunks, then
    send one terminal event. Return 0 for COMPLETE, 4 cancellation or 1
    failure. No browser is started and nothing is written.
    """
    diagnostics.record('operation.started', job_id=job_id, operation='resume_reader')
    try:
        check_cancel()
        rows = _read_verified_rows(npwp, year)
        _emit_rows(job_id, rows, emit, check_cancel)
        diagnostics.record('operation.finished', job_id=job_id,
                           operation='resume_reader', status='COMPLETE',
                           processed=len(rows))
        _terminal(emit, job_id, 'COMPLETE', 'Data resume berhasil dibaca.')
        return 0
    except CaptureCancelled:
        diagnostics.record('operation.cancelled', job_id=job_id,
                           operation='resume_reader', level='INFO')
        _terminal(emit, job_id, 'CANCELLED', 'Pembacaan resume dihentikan.')
        return 4
    except Exception as error:
        diagnostics.record('operation.failed', job_id=job_id,
                           operation='resume_reader', level='ERROR', error=error)
        _terminal(emit, job_id, 'ERROR',
                  'resume.xlsx tidak dapat dibaca. Periksa folder Downloads lalu coba lagi.')
        return 1
