"""Ringkas waktu per fase dari log diagnostik JSONL; hanya baca, tidak menulis apa pun.

Alat pengukuran lokal (bukan bukti verifikasi): membaca ``diag-*.jsonl`` dari
folder log dan merangkum durasi ``phase.completed`` per fase serta kategori,
dipakai untuk menjawab "di mana waktu satu run habis" sebelum optimasi apa pun.
"""
import argparse
import json
import math
import statistics
import sys
from pathlib import Path

# Urutan kategori mengikuti alur satu run; fase di luar daftar masuk 'other'.
CATEGORIES = (
    (('authentication', 'cli_'), 'startup & login'),
    (('inventory', 'list_restore', 'panel_', 'table', 'accordion_expand', 'kkp_'),
     'inventory browse'),
    (('detail', 'return_detail', 'open_detail', 'json_'), 'detail capture'),
    (('export',), 'export'),
    (('verify',), 'verify'),
    (('publish',), 'publish'),
    (('pdf',), 'pdf'),
    (('runtime',), 'runtime'),
    (('faktur',), 'faktur'),
)


def category_of(phase):
    for prefixes, label in CATEGORIES:
        if any(phase.startswith(prefix) for prefix in prefixes):
            return label
    return 'other'


def load_rows(logs):
    """Yield parsed JSON objects from every diag-*.jsonl under ``logs``."""
    for path in sorted(Path(logs).glob('diag-*.jsonl')):
        with path.open(encoding='utf-8') as stream:
            for line in stream:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    yield row


def select(rows, *, session=None, job=None, role=None):
    for row in rows:
        if session is not None and row.get('session_id') != session:
            continue
        if job is not None and row.get('job_ref') != job:
            continue
        if role is not None and row.get('role') != role:
            continue
        yield row


def _finite_duration(value):
    """Accept only real, nonnegative, finite numbers; refuse bool and NaN/inf."""
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value) and value >= 0)


def summarize(rows):
    """Aggregate phase timings across the selected rows.

    Returns ``{'sessions': [...], 'phases': {phase: {...}}, 'failed': {phase: n}}``.
    Session wall time is the largest ``elapsed_ms`` seen for that session.
    """
    walls = {}
    phases = {}
    failed = {}
    for row in rows:
        identity = row.get('session_id')
        elapsed = row.get('elapsed_ms')
        if identity is not None and _finite_duration(elapsed):
            walls[identity] = max(walls.get(identity, 0.0), elapsed)
        event = row.get('event')
        phase = row.get('phase')
        if not isinstance(phase, str):
            continue
        if event == 'phase.completed':
            duration = row.get('duration_ms')
            if _finite_duration(duration):
                entry = phases.setdefault(phase, {'count': 0, 'total_ms': 0.0, 'values': []})
                entry['count'] += 1
                entry['total_ms'] += duration
                entry['values'].append(duration)
        elif event in ('phase.failed', 'phase.cancelled'):
            failed[phase] = failed.get(phase, 0) + 1
    for entry in phases.values():
        values = entry.pop('values')
        entry['median_ms'] = statistics.median(values)
        entry['max_ms'] = max(values)
    return {'sessions': sorted(walls.values()), 'phases': phases, 'failed': failed}


def report(summary, wall_unit=1000.0, filtered=False):
    """Render the summary as a fixed text table (seconds).

    Durations cover completed phases only; a phase that only failed or was
    cancelled gets a row without duration statistics.
    """
    wall_total = sum(summary['sessions'])
    lines = []
    if not summary['sessions']:
        return 'Tidak ada sesi yang cocok dengan filter.'
    lines.append(f"Sesi: {len(summary['sessions'])}; total wall "
                 f"{wall_total / wall_unit:.1f} s; terpanjang "
                 f"{max(summary['sessions']) / wall_unit:.1f} s")
    lines.append(f"{'phase':<34}{'category':<20}{'n':>5}{'total s':>10}{'median s':>10}"
                 f"{'max s':>9}{'fail':>6}")
    names = set(summary['phases']) | set(summary['failed'])
    ordered = sorted(names, key=lambda phase: (-summary['phases'].get(phase, {}).get('total_ms',
                                                                                0.0), phase))
    for phase in ordered:
        entry = summary['phases'].get(phase)
        if entry is None:
            lines.append(f"{phase:<34}{category_of(phase):<20}{0:>5}{'-':>10}{'-':>10}"
                         f"{'-':>9}{summary['failed'][phase]:>6}")
            continue
        lines.append(f"{phase:<34}{category_of(phase):<20}{entry['count']:>5}"
                     f"{entry['total_ms'] / wall_unit:>10.2f}{entry['median_ms'] / wall_unit:>10.3f}"
                     f"{entry['max_ms'] / wall_unit:>9.3f}"
                     f"{summary['failed'].get(phase, 0):>6}")
    lines.append('Durasi hanya dari fase yang selesai; baris tanpa durasi berarti '
                 'fase hanya gagal atau dibatalkan.')
    if filtered:
        lines.append('Wall dihitung dari elapsed seluruh sesi (sejak awal sesi), '
                     'bukan hanya job/role yang difilter.')
    if wall_total:
        lines.append('')
        lines.append(f"{'category':<20}{'total s':>10}{'share of wall':>15}")
        totals = {}
        for phase, entry in summary['phases'].items():
            label = category_of(phase)
            totals[label] = totals.get(label, 0.0) + entry['total_ms']
        for label, total in sorted(totals.items(), key=lambda item: -item[1]):
            lines.append(f"{label:<20}{total / wall_unit:>10.2f}"
                         f"{100.0 * total / wall_unit:>14.1f}%")
        lines.append('Bagian bisa melebihi 100% karena fase bisa tumpang tindih '
                     'dan wall hanya dihitung dari event ber-stempel waktu.')
    return '\n'.join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--logs', type=Path, default=None,
                        help='Folder log (default: root diagnostik aplikasi).')
    parser.add_argument('--session', default=None, help='Filter session_id persis.')
    parser.add_argument('--job', default=None, help='Filter job_ref persis.')
    parser.add_argument('--role', choices=('cli', 'worker', 'gui'), default=None)
    parser.add_argument('--json', action='store_true', help='Cetak ringkasan JSON.')
    args = parser.parse_args(argv)
    logs = args.logs
    if logs is None:
        try:
            from spt_desktop.diagnostics import default_root
            logs = default_root() / 'logs'
        except Exception:
            parser.error('Folder log tidak dapat ditentukan; gunakan --logs.')
    if not logs.is_dir():
        parser.error(f'Folder log tidak ada: {logs}')
    summary = summarize(select(load_rows(logs), session=args.session, job=args.job, role=args.role))
    if args.json:
        print(json.dumps(summary, indent=2, sort_keys=True))
    else:
        print(report(summary, filtered=bool(args.job or args.role)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
