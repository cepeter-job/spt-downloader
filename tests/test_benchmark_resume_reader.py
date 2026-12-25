"""Ringkasan benchmark pembaca resume harus tetap merender kelompok tanpa sampel lolos."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def benchmark_module():
    path = ROOT / 'scripts' / 'benchmark_resume_reader.py'
    spec = importlib.util.spec_from_file_location('benchmark_resume_reader', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _report(rows):
    module = benchmark_module()
    lines = ['## Resume reader benchmark']
    ok = module._append_group_summaries({'rows': rows}, lines)
    return ok, lines


def test_summary_renders_every_group_when_all_samples_pass():
    rows = [{'records': 48, 'mode': 'openpyxl_index', 'status': 'ok', 'seconds': 1.0},
            {'records': 48, 'mode': 'openpyxl_index', 'status': 'ok', 'seconds': 3.0}]
    ok, lines = _report(rows)
    assert ok is True
    assert '| 48 | openpyxl_index | 2/2 | 2.000 | 3.000 |' in lines


def test_summary_renders_unavailable_statistics_and_keeps_failure_status():
    rows = [{'records': 48, 'mode': 'openpyxl_index', 'status': 'timeout', 'seconds': None},
            {'records': 48, 'mode': 'openpyxl_index', 'status': 'failed', 'seconds': None},
            {'records': 480, 'mode': 'calamine_index', 'status': 'ok', 'seconds': 0.5}]
    ok, lines = _report(rows)
    assert ok is False
    assert '| 48 | openpyxl_index | 0/2 | n/a | n/a |' in lines
    assert '| 480 | calamine_index | 1/1 | 0.500 | 0.500 |' in lines
    # Every records/mode group keeps a table row even with zero passed samples.
    assert '| 48 | calamine_index | 0/0 | n/a | n/a |' in lines
    assert '| 480 | openpyxl_index | 0/0 | n/a | n/a |' in lines
