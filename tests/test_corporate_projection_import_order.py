"""Fresh-process import order for corporate projection slices; runners only."""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SLICES = {
    'coretax_corporate_projection_l10c': 'project_l10c',
    'coretax_corporate_projection_l11b': 'project_l11b',
    'coretax_corporate_projection_l11c': 'project_l11c',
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
        'assert core.L11B_CONTROL_KIND\n'
        'import coretax_corporate_projection_l10c\n'
        'import coretax_corporate_projection_l11b\n'
        'import coretax_corporate_projection_l11c\n'
    )
    result = subprocess.run([sys.executable, '-c', code], cwd=ROOT,
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
