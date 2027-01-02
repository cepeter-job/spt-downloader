"""Synthetic build report helpers; no collected tests or shared mutable test state."""
from spt_desktop.runtime import WORKER_FILES


def qt_report():
    return {
        'ok': True, 'frozen': True, 'uv_bundled': True, 'bits': 64,
        'python': '3.14.8', 'python_implementation': 'CPython', 'free_threaded': False,
        'worker_python': '3.14.8', 'worker_resources': list(WORKER_FILES),
        'diagnostics': {'schema': 1, 'safe_logging': True},
        'frontend': 'qt-widgets', 'platform': 'windows', 'qt': '6.12.1',
        'pyside6': '6.12.1', 'shiboken6': '6.12.1',
        'build_info': {'schema': 1, 'commit': 'a' * 40, 'run_id': '123', 'run_attempt': 2},
        'checks': {'layout_b_wide': True, 'layout_b_compact': True, 'stop_visible': True,
                   'material_theme': True},
        'selection_sorting': True, 'credentials_accessed': False, 'live_scrape': False,
    }
