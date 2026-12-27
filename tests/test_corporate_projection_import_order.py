"""Fresh-process import order for corporate projection slices; runners only."""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SLICES = {
    'coretax_corporate_projection_induk': 'project_induk',
    'coretax_corporate_projection_l10a': 'project_l10a',
    'coretax_corporate_projection_l10b': 'l10b_nondisplay_covered',
    'coretax_corporate_projection_l10c': 'project_l10c',
    'coretax_corporate_projection_l11a': 'project_l11a',
    'coretax_corporate_projection_l11b': 'project_l11b',
    'coretax_corporate_projection_l11c': 'project_l11c',
    'coretax_corporate_projection_l1a': 'project_l1a',
    'coretax_corporate_projection_l1d': 'project_l1d',
    'coretax_corporate_projection_l2': 'project_l2',
    'coretax_corporate_projection_l3': 'project_l3',
    'coretax_corporate_projection_l4': 'project_l4',
    'coretax_corporate_projection_l6': 'project_l6',
    'coretax_corporate_projection_l7': 'l7_projection_complete',
    'coretax_corporate_projection_l8': 'project_l8',
    'coretax_corporate_projection_l9': 'project_l9',
}


@pytest.mark.parametrize('module,name', SLICES.items())
def test_slice_imports_first_without_partial_compatibility_cycle(module, name):
    # Endgame: the lazy core bridge (registries, wrappers, module __getattr__)
    # is removed. Importing any slice first must still load cleanly: slices
    # back-edge to core only for resident helpers, and core never imports a
    # form slice at module top level (the apply_projections dispatcher resolves
    # slices at call time). The entrypoint is the slice's own callable and core
    # finishes initializing with its residents/dispatcher, no partial cycle.
    code = (
        f'import {module} as slice_module\n'
        'import coretax_corporate_projection as core\n'
        f'assert callable(getattr(slice_module, {name!r}))\n'
        'assert callable(core.apply_projections)\n'
        'assert core.BUILD_DIGESTS\n'
    )
    result = subprocess.run([sys.executable, '-c', code], cwd=ROOT,
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr


def test_compatibility_module_imports_slices_in_any_order():
    # Core first, then every form slice in one fresh process: no import-order
    # failure, core residents/dispatcher are present, and each slice entrypoint
    # is callable on its owning slice module (no lazy core re-export).
    code = (
        'import coretax_corporate_projection as core\n'
        'import importlib\n'
        'assert callable(core.apply_projections)\n'
        'assert core.BUILD_DIGESTS\n'
        + ''.join(
            f'mod = importlib.import_module({module!r})\n'
            f'assert callable(getattr(mod, {name!r}))\n'
            for module, name in SLICES.items()
        )
    )
    result = subprocess.run([sys.executable, '-c', code], cwd=ROOT,
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr


def test_leaf_base_import_is_cycle_free_in_fresh_process():
    # The coercion leaf loads without the large compatibility core: base imports
    # coretax_json and coretax_masa_bindings, and json's only core references are
    # function-level lazy while masa has none. A fresh interpreter proves no
    # top-level back edge and that the shared helpers are the leaf objects.
    code = (
        'import coretax_corporate_projection_base as base\n'
        'import sys\n'
        "assert 'coretax_corporate_projection' not in sys.modules\n"
        'assert callable(base.coerce_integer)\n'
        'assert callable(base.coerce_ordered_sum)\n'
        'assert callable(base.coerce_text)\n'
    )
    result = subprocess.run([sys.executable, '-c', code], cwd=ROOT,
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
