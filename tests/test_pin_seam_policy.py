"""Tests must reach the corporate allowlist through the loader seam.

``coretax_corporate_projection`` still exposes ``BUILD_DIGESTS`` and its
per-form siblings as reviewed snapshots, but production no longer reads them
for admission -- every consumer resolves the allowlist per call through
``coretax_build_pins.load_build_pins``. A test that patches the snapshot
therefore simulates a defect the consumer cannot see: the refusal never fires
and the test passes for the wrong reason.

That exact mistake caused three consecutive red CI runs on the call-time pin
migration (#379). This guard makes it fail at collection instead.

The check is AST-based and module-scoped on purpose:

* A grep for ``BUILD_DIGESTS`` would also hit ``coretax_pph21_projection`` and
  ``coretax_masa_bindings``. PPh21 now shares the call-time loader seam;
  Masa bindings now use the same seam as well.
* ``setattr(module(), name, ...)`` with a computed name, an aliased
  ``monkeypatch``, or a ``setitem`` on a dict reached indirectly are all the
  same defect, and a text search misses every one of them.
"""
import ast
from pathlib import Path

import pytest

import coretax_corporate_projection as corporate_projection

ROOT = Path(__file__).resolve().parent
TARGET_MODULE = 'coretax_corporate_projection'

# The reviewed snapshots a test must not patch. Production reads none of these
# for admission; they exist for reference and for provenance reporting.
FROZEN_NAMES = frozenset(
    name for name in dir(corporate_projection) if name.endswith('BUILD_DIGESTS'))

_MUTATORS = ('setattr', 'setitem', 'delitem', 'delattr')


def _module_aliases(tree):
    """Map local names to the dotted module they are bound to.

    Covers ``import x as y``, ``import x`` and ``y = importlib.import_module(...)``,
    which is how these tests reach a module without a top-level import.
    """
    aliases = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                aliases[alias.asname or alias.name.split('.')[0]] = alias.name
        elif isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                aliases[alias.asname or alias.name] = f'{node.module}.{alias.name}'
        elif isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            call = node.value
            if (isinstance(call.func, ast.Attribute) and call.func.attr == 'import_module'
                    and call.args and isinstance(call.args[0], ast.Constant)
                    and isinstance(call.args[0].value, str)):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        aliases[target.id] = call.args[0].value
    return aliases


def _module_functions(tree):
    """Local helper functions that return the target module."""
    names = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        for inner in ast.walk(node):
            if (isinstance(inner, ast.Return) and isinstance(inner.value, ast.Call)
                    and isinstance(inner.value.func, ast.Attribute)
                    and inner.value.func.attr == 'import_module'
                    and inner.value.args
                    and isinstance(inner.value.args[0], ast.Constant)
                    and inner.value.args[0].value == TARGET_MODULE):
                names.add(node.name)
                break
    return names


def _resolved_module(node, aliases, module_functions):
    """The dotted module an expression evaluates to, or None."""
    if isinstance(node, ast.Name):
        if node.id in module_functions:
            return TARGET_MODULE
        return aliases.get(node.id)
    if isinstance(node, ast.Attribute):
        base = _resolved_module(node.value, aliases, module_functions)
        return f'{base}.{node.attr}' if base else None
    if isinstance(node, ast.Call):
        return _resolved_module(node.func, aliases, module_functions)
    return None


def _is_frozen_target(node, aliases, module_functions):
    """True when the expression denotes a frozen corporate snapshot."""
    if isinstance(node, ast.Attribute) and node.attr in FROZEN_NAMES:
        return _resolved_module(node.value, aliases, module_functions) == TARGET_MODULE
    if isinstance(node, ast.Name) and node.id in FROZEN_NAMES:
        return _resolved_module(node, aliases, module_functions) == TARGET_MODULE
    return False


def _offending_lines(tree):
    """(line, mutator, detail) for mutations that write a frozen snapshot."""
    aliases = _module_aliases(tree)
    module_functions = _module_functions(tree)
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not isinstance(func, ast.Attribute) or func.attr not in _MUTATORS:
            continue
        if len(node.args) < 2:
            continue
        if func.attr in ('setitem', 'delitem'):
            # setitem(mapping, key, value) / delitem(mapping, key): the frozen
            # dict is the mapping itself, so any key is the same defect.
            if _is_frozen_target(node.args[0], aliases, module_functions):
                found.append((node.lineno, func.attr, 'frozen dict'))
            continue
        # setattr(target, 'NAME', value): the target is the module, the frozen
        # snapshot is named either by a string or by the attribute itself.
        name = node.args[1]
        if _resolved_module(node.args[0], aliases, module_functions) != TARGET_MODULE:
            continue
        if isinstance(name, ast.Constant) and name.value in FROZEN_NAMES:
            found.append((node.lineno, func.attr, name.value))
        elif _is_frozen_target(name, aliases, module_functions):
            found.append((node.lineno, func.attr, 'frozen dict'))
    return found


def test_no_test_patches_a_frozen_corporate_build_digest_snapshot():
    offenders = []
    for path in sorted(ROOT.glob('test_*.py')):
        if path.name == Path(__file__).name:
            continue
        tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
        for lineno, mutator, detail in _offending_lines(tree):
            offenders.append(f'{path.name}:{lineno} {mutator}(..., {detail})')
    assert not offenders, (
        'Tests must override the corporate allowlist through the pin_override '
        'loader seam (tests/conftest.py), not a frozen BUILD_DIGESTS snapshot -- '
        'the consumers resolve pins per call and would never see the patch:\n  '
        + '\n  '.join(offenders))


def test_the_guard_catches_every_mutation_shape():
    """Prove the AST check is not vacuous: each shape must be detected."""
    samples = {
        'setattr-literal': (
            "import coretax_corporate_projection as projection\n"
            "monkeypatch.setattr(projection, 'BUILD_DIGESTS', {})"),
        'setattr-attribute': (
            "import coretax_corporate_projection as projection\n"
            "monkeypatch.setattr(projection, projection.BUILD_DIGESTS, {})"),
        'setitem': (
            "import coretax_corporate_projection as projection\n"
            "monkeypatch.setitem(projection.BUILD_DIGESTS, url, 'x')"),
        'delitem': (
            "import coretax_corporate_projection as projection\n"
            "monkeypatch.delitem(projection.BUILD_DIGESTS, url)"),
        'per-form-sibling': (
            "import coretax_corporate_projection as projection\n"
            "monkeypatch.setattr(projection, 'L7_NEGATIVE_BUILD_DIGESTS', {})"),
        'import-module-helper': (
            "def module():\n"
            "    return importlib.import_module('coretax_corporate_projection')\n"
            "monkeypatch.setattr(module(), 'BUILD_DIGESTS', {})"),
        'aliased-import': (
            "import coretax_corporate_projection as projection\n"
            "monkeypatch.setattr(projection, 'L2_BUILD_DIGESTS', {})"),
    }
    for label, source in samples.items():
        assert _offending_lines(ast.parse(source)), f'the guard must reject {label}'


def test_the_guard_ignores_the_canonical_seam_and_other_modules():
    """The seam, unrelated attrs and other modules' snapshots stay legal."""
    clean = [
        "pin_override(monkeypatch, {})",
        "monkeypatch.setattr(driver, 'CIT_SOURCE_SHA256', digest)",
        "monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))",
        "monkeypatch.setattr(module(), 'CIT_SOURCE', url)",
        # The corporate-only scan does not match other modules.
        "monkeypatch.setattr(pph21, 'BUILD_DIGESTS', {})",
        "monkeypatch.setattr(masa, 'BUILD_DIGESTS', {})",
    ]
    for source in clean:
        assert not _offending_lines(ast.parse(source)), f'must allow: {source}'


def test_every_frozen_snapshot_is_still_defined():
    """The guard must not silently stop matching after a rename."""
    for name in sorted(FROZEN_NAMES):
        assert hasattr(corporate_projection, name), f'{name} vanished; update FROZEN_NAMES'
@pytest.mark.parametrize('module', ['coretax_pph21_observer', 'coretax_pph21_projection',
                                    'coretax_masa_observer', 'coretax_masa_projection', 'coretax_masa_bindings'])
def test_masa_fixtures_use_call_time_pin_seam(monkeypatch, module):
    monkeypatch.setitem(globals(), 'TARGET_MODULE', module)
    monkeypatch.setitem(globals(), 'FROZEN_NAMES', frozenset({'BUILD_DIGESTS'}))
    invalid = f"import {module} as target\nmonkeypatch.setattr(target, 'BUILD_DIGESTS', {{}})"
    assert _offending_lines(ast.parse(invalid))
    offenders = []
    for path in sorted(ROOT.glob('test_*.py')):
        if path.name == Path(__file__).name:
            continue
        tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
        for line, operation, detail in _offending_lines(tree):
            offenders.append(f'{path.name}:{line} {operation}(..., {detail})')
    assert not offenders, 'Use pin_override for Masa call-time build pins:\n' + '\n'.join(offenders)
