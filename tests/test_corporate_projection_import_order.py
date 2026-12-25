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
    code = (
        f'import {module} as slice_module\n'
        'import coretax_corporate_projection as core\n'
        f'assert core.{name} is slice_module.{name}\n'
        f'assert callable(getattr(core, {name!r}))\n'
    )
    result = subprocess.run([sys.executable, '-c', code], cwd=ROOT,
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr


def test_compatibility_module_imports_slices_in_any_order():
    code = (
        'import coretax_corporate_projection as core\n'
        'assert core.project_l10c and core.project_l11b and core.project_l11c\n'
        'assert core.project_induk and core.project_l3 and core.project_l11a\n'
        'assert core.L11B_CONTROL_KIND\n'
        + ''.join(f'import {module}\n' for module in SLICES)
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
