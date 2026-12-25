"""Pengukur fase diagnostik harus menghitung durasi, kegagalan dan kategori dengan benar."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def profile_module():
    path = ROOT / 'scripts' / 'profile_phases.py'
    spec = importlib.util.spec_from_file_location('profile_phases', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_log(folder, name, rows):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(
        ''.join(json.dumps(row) + '\n' for row in rows), encoding='utf-8')


def test_summarize_aggregates_completed_phases_and_session_walls(tmp_path):
    module = profile_module()
    write_log(tmp_path, 'diag-1.jsonl', [
        {'session_id': 's1', 'elapsed_ms': 10.0, 'event': 'session.started'},
        {'session_id': 's1', 'elapsed_ms': 100.0, 'event': 'phase.started', 'phase': 'inventory'},
        {'session_id': 's1', 'elapsed_ms': 250.0, 'event': 'phase.completed',
         'phase': 'inventory', 'duration_ms': 150.0},
        {'session_id': 's1', 'elapsed_ms': 300.0, 'event': 'phase.completed',
         'phase': 'inventory', 'duration_ms': 50.0},
        {'session_id': 's1', 'elapsed_ms': 400.0, 'event': 'phase.completed',
         'phase': 'verify', 'duration_ms': 100.0},
        {'session_id': 's2', 'elapsed_ms': 900.0, 'event': 'phase.completed',
         'phase': 'export', 'duration_ms': 900.0},
    ])
    write_log(tmp_path, 'diag-2.jsonl', [
        {'session_id': 's1', 'elapsed_ms': 500.0, 'event': 'phase.failed',
         'phase': 'publish', 'duration_ms': 20.0},
        # Baris rusak dan non-dikt harus dilewati tanpa menghentikan analisis.
        'not json',
        [1, 2, 3],
        {'session_id': 's1', 'elapsed_ms': 600.0, 'event': 'phase.completed',
         'phase': 'inventory', 'duration_ms': 'bukan angka'},
    ])
    summary = module.summarize(module.load_rows(tmp_path))
    assert summary['sessions'] == [600.0, 900.0]
    assert summary['phases']['inventory'] == {'count': 2, 'total_ms': 200.0,
                                              'median_ms': 100.0, 'max_ms': 150.0}
    assert summary['phases']['verify']['count'] == 1
    assert summary['phases']['export']['total_ms'] == 900.0
    assert summary['failed'] == {'publish': 1}


def test_select_filters_session_job_and_role(tmp_path):
    module = profile_module()
    rows = [
        {'session_id': 's1', 'role': 'cli', 'job_ref': 'a' * 32, 'event': 'phase.completed',
         'phase': 'verify', 'duration_ms': 1.0},
        {'session_id': 's2', 'role': 'worker', 'job_ref': 'a' * 32, 'event': 'phase.completed',
         'phase': 'verify', 'duration_ms': 2.0},
        {'session_id': 's2', 'role': 'worker', 'job_ref': 'b' * 32, 'event': 'phase.completed',
         'phase': 'verify', 'duration_ms': 3.0},
    ]
    picked = list(module.select(iter(rows), session='s2', job='a' * 32, role='worker'))
    assert [row['duration_ms'] for row in picked] == [2.0]


def test_category_of_maps_run_flow_prefixes():
    module = profile_module()
    assert module.category_of('authentication') == 'startup & login'
    assert module.category_of('cli_browser_startup') == 'startup & login'
    assert module.category_of('inventory') == 'inventory browse'
    assert module.category_of('list_restore_pagination') == 'inventory browse'
    assert module.category_of('kkp_pre_row_inventory') == 'inventory browse'
    assert module.category_of('return_detail') == 'detail capture'
    assert module.category_of('json_project') == 'detail capture'
    assert module.category_of('export') == 'export'
    assert module.category_of('verify') == 'verify'
    assert module.category_of('publish') == 'publish'
    assert module.category_of('unknown_phase') == 'other'


def test_report_renders_table_and_category_shares(capsys):
    module = profile_module()
    summary = {'sessions': [1000.0],
               'phases': {'inventory': {'count': 2, 'total_ms': 600.0, 'median_ms': 300.0,
                                        'max_ms': 300.0},
                          'verify': {'count': 1, 'total_ms': 100.0, 'median_ms': 100.0,
                                     'max_ms': 100.0}},
               'failed': {'inventory': 1}}
    text = module.report(summary)
    assert 'Sesi: 1; total wall 1.0 s' in text
    assert 'inventory' in text and 'inventory browse' in text
    assert '60.0' in text and '14.1%' not in text
    assert 'share of wall' in text and '60.0%' in text and '10.0%' in text
    assert 'tumpang tindih' in text
    assert 'Durasi hanya dari fase yang selesai' in text
    assert module.report({'sessions': [], 'phases': {}, 'failed': {}}) == \
        'Tidak ada sesi yang cocok dengan filter.'


def test_report_includes_failure_only_phases_and_filtered_wall_note():
    module = profile_module()
    summary = {'sessions': [4000.0],
               'phases': {'verify': {'count': 1, 'total_ms': 100.0, 'median_ms': 100.0,
                                     'max_ms': 100.0}},
               'failed': {'publish': 2}}
    text = module.report(summary, filtered=True)
    assert 'publish' in text and 'publish' in text.splitlines()[3]
    assert '2' in text.splitlines()[3]
    assert 'Wall dihitung dari elapsed seluruh sesi' in text
    assert 'fase hanya gagal atau dibatalkan' in text


def test_summarize_rejects_nonfinite_and_boolean_durations():
    module = profile_module()
    rows = [
        {'session_id': 's1', 'elapsed_ms': 100.0, 'event': 'phase.completed',
         'phase': 'verify', 'duration_ms': 50.0},
        {'session_id': 's1', 'elapsed_ms': True, 'event': 'phase.completed',
         'phase': 'verify', 'duration_ms': True},
        {'session_id': 's1', 'elapsed_ms': float('nan'), 'event': 'phase.completed',
         'phase': 'verify', 'duration_ms': float('inf')},
        {'session_id': 's1', 'elapsed_ms': float('nan'), 'event': 'phase.failed',
         'phase': 'publish'},
    ]
    summary = module.summarize(rows)
    assert summary['sessions'] == [100.0]
    assert summary['phases']['verify'] == {'count': 1, 'total_ms': 50.0,
                                           'median_ms': 50.0, 'max_ms': 50.0}
    assert summary['failed'] == {'publish': 1}


def test_main_reads_logs_folder_and_json_output(tmp_path, capsys, monkeypatch):
    module = profile_module()
    write_log(tmp_path, 'diag-1.jsonl', [
        {'session_id': 's1', 'elapsed_ms': 1000.0, 'event': 'phase.completed',
         'phase': 'publish', 'duration_ms': 250.0},
    ])
    assert module.main(['--logs', str(tmp_path), '--json']) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload['phases']['publish']['total_ms'] == 250.0
    assert module.main(['--logs', str(tmp_path)]) == 0
    text = capsys.readouterr().out
    assert 'publish' in text and 'Sesi: 1' in text
