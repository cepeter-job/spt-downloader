# qt-material Theme Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make qt-material 2.17 (light theme, brand blue `#0b66b4`) the app-wide Qt style, with the workspace keeping only its scoped domain rules.

**Architecture:** A new `apply_theme(application)` in `spt_desktop/ui_style.py` renders qt-material's `light_blue.xml` via `build_stylesheet`, overrides `primaryColor` and `font_family` through the `extra` dict, strips the generated universal `font-size` declaration (so widget `QFont` point sizes keep their meaning), and installs the result on the `QApplication`. The launcher and the GUI self-test both apply it; packaging collects `qt_material` package data.

**Tech Stack:** PySide6 (Qt Widgets), qt-material 2.17, Jinja2 3.1.6, MarkupSafe 3.0.4, PyInstaller 6.22.3, uv-locked wheels with sha256 hashes.

**Spec:** `docs/superpowers/specs/2027-01-01-qt-material-theme-design.md`

## Global Constraints

- GitHub runners only for pytest, GUI fixtures, self-tests, builds and automated EXE execution. Local runs are not execution evidence; verification is exact-head CI on the PR.
- GUI self-tests use `require(condition, fixed_description)`, never `assert`.
- Dependencies are hash-pinned; CI installs with `uv pip sync --require-hashes --only-binary :all:`.
- `locks/desktop-qt-windows.txt` is hand-maintained (not in `scripts/update_locks.LOCK_INPUTS`); the worker never installs it. CI's `update_locks --check` does not cover it.
- Frozen EXE embeds stylesheets as Python constants; no editable runtime style loading.
- Docs in English. Commit only source, docs and synthetic tests; no real taxpayer data.
- `qt_material` must be imported only after a PySide binding is already in `sys.modules` (its binding import is guarded by `"PySide6" in sys.modules`); keep the import lazy inside the apply function.
- Workspace central-widget stylesheet must stay exactly the `resources/ui/*.qss` file text (tests assert equality).

## Review Focus

1. Universal `font-size: 13px` in qt-material's `* { ... }` block would override every widget point size (12pt contact label, `+3`/`+2` headings) and shift wrapping geometry. Test: Task 1 asserts no `font-size` declaration inside the `*` block of the applied stylesheet.
2. `qt_material` imported before any PySide6 import silently disables its Qt bindings (empty theme). Test: Task 1 unit test runs `apply_theme` in a process where `PySide6.QtWidgets` is imported first and asserts a non-empty stylesheet with `QPushButton` rules; Task 2's frozen gate re-proves it in the EXE.
3. Roboto replacing the system font shifts text metrics and the locked geometry gates. Test: Task 1 asserts the applied stylesheet contains the application's own `font().family()` and not `Roboto` as the universal family.
4. Frozen EXE missing `qt_material` package data (theme XMLs, template, fonts) renders no theme. Tests: Task 4 pins `--collect-data qt_material` in the packaging command; Task 2's self-test gate fails the build if the theme is absent.
5. Trimming `workspace.qss` could delete domain state rules or break the stylesheet-equality tests. Tests: Task 3 asserts the trimmed file keeps every `role=`/`auditState=`/`resumeState=`/`resultStatus`/`panel=` selector group and that no generic `QPushButton {`/`QLineEdit`/`QComboBox` base rules remain.

---

### Task 1: Theme entry point and lock pins

**Files:**
- Modify: `locks/desktop-qt-windows.txt`
- Modify: `spt_desktop/ui_style.py`
- Test: `tests/test_qt_desktop.py`
- Test: `tests/test_dependency_locks.py`

**Interfaces:**
- Consumes: `qt_material.build_stylesheet(theme, extra={...})` (returns the QSS string); `qt_material` import must happen after `PySide6` is importable in-process.
- Produces: `apply_theme(application: QApplication) -> None` in `spt_desktop/ui_style.py`; module-level helper `_strip_universal_font_size(stylesheet: str) -> str`. Task 2 calls `apply_theme`; Task 2's self-test gate relies on `apply_theme` leaving `'QPushButton'` rules in `application.styleSheet()`.

- [ ] **Step 1: Add the lock pins**

Append to `locks/desktop-qt-windows.txt`, matching its existing `name==version \` + `--hash=sha256:...` style:

```
qt-material==2.17 \
    --hash=sha256:660523341ae45b79d222bf15e202ec76ba3bf5e7e82170b66759738d7bb4873d
jinja2==3.1.6 \
    --hash=sha256:85ece4451f492d0c13c5dd7c13a64681a86afae63a5f347908daf103ce6d2f67
markupsafe==3.0.4 \
    --hash=sha256:c1bc67752d5f21013cfe430df4062441714eab79f65a6a05e01505957e9c35fe
```

(markupsafe hash is the `cp314-cp314-win_amd64` wheel, corrected after the first CI sync caught a cp315 transcription; the header comment already scopes this lock to Windows x64 CPython.)

- [ ] **Step 2: Write the failing lock test**

In `tests/test_dependency_locks.py`, add a plain-text test (no uv, no install): read `locks/desktop-qt-windows.txt` and assert it contains pinned lines for `qt-material==2.17`, `jinja2==3.1.6`, `markupsafe==3.0.4`, `pyside6-essentials==6.12.1`, `shiboken6==6.12.1`, each with a `--hash=sha256:` value, and that `jinja2`/`markupsafe` do not appear in `locks/runtime.txt` (GUI-only scope).

- [ ] **Step 3: Write the failing theme unit tests**

In `tests/test_qt_desktop.py` (Qt-gated file; CI installs the desktop-Qt lock there), add tests using the file's existing QApplication handling. Import `QFontInfo` from `PySide6.QtGui` in the test file:

```python
def test_apply_theme_installs_material_light_blue_brand_style(qt):
    application = QApplication.instance() or QApplication([])
    from spt_desktop.ui_style import apply_theme
    apply_theme(application)
    stylesheet = application.styleSheet()
    assert '#0b66b4' in stylesheet
    assert 'QPushButton' in stylesheet
    assert f"font-family: \"{application.font().family()}\"" in stylesheet
    star = stylesheet[stylesheet.index('* {'):stylesheet.index('}', stylesheet.index('* {'))]
    assert 'font-size' not in star
    assert application.style().objectName() == 'Fusion'
```

```python
def test_apply_theme_keeps_widget_point_sizes_visible(qt):
    application = QApplication.instance() or QApplication([])
    from spt_desktop.ui_style import apply_theme
    apply_theme(application)
    label = QLabel('contact')
    font = label.font()
    font.setPointSize(12)
    label.setFont(font)
    label.show()
    application.processEvents()
    assert QFontInfo(label.font()).pointSize() == 12  # -1 if a QSS px size overrode it
```

- [ ] **Step 4: Implement `apply_theme` and `_strip_universal_font_size`**

In `spt_desktop/ui_style.py`:

```python
def _strip_universal_font_size(stylesheet: str) -> str:
    start = stylesheet.index('* {')
    end = stylesheet.index('}', start)
    block = stylesheet[start:end]
    stripped = re.sub(r'\s*font-size:[^;]+;', '', block, count=1)
    return stylesheet[:start] + stripped + stylesheet[end:]
```

`apply_theme(application)`: import `PySide6.QtWidgets` first, then `from qt_material import build_stylesheet`; call `application.setStyle('Fusion')`; build with `theme='light_blue.xml'` and `extra={'primaryColor': '#0b66b4', 'font_family': f'"{application.font().family()}"', 'density_scale': '0'}`; strip the universal font-size, every positive fixed `height: NNpx` (qt-material pins control heights; the workspace contracts own metrics) and every `text-transform` (id-ID.xml owns rendered copy); `application.setStyleSheet(result)`. Add `import re` at module top.

- [ ] **Step 5: Verify via CI**

Push the branch and open the PR. Require the `Windows Qt desktop` job green with the new tests listed as passed at the pushed head. No local pytest — runners only.

- [ ] **Step 6: Commit**

```bash
git add locks/desktop-qt-windows.txt spt_desktop/ui_style.py tests/test_qt_desktop.py tests/test_dependency_locks.py
git commit -m "feat(qt): apply qt-material light blue theme with brand primary"
```

### Task 2: Launcher wiring, self-test gate, frozen validator

**Files:**
- Modify: `spt_qt.py` (in `main()`, after `application = QApplication([])`)
- Modify: `spt_desktop/qt_self_test.py` (`self_test`, `_check_layout`)
- Modify: `build_desktop.py` (`validate_qt_report` expected `checks` set)
- Modify: `tests/support_build_reports.py` (`qt_report` fixture)
- Modify: `tests/test_desktop_build.py` (parametrized checks)
- Modify: `tests/test_qt_desktop.py` (qt self-test report fixture keys)
- Test: the same files; behavior pinned by the updated fixtures and validator tests

**Interfaces:**
- Consumes: `apply_theme` from Task 1.
- Produces: self-test check key `'material_theme'` (bool) in the Qt self-test report `checks` dict; `_check_layout` returns it; `validate_qt_report` requires `set(checks) == {'layout_b_wide', 'layout_b_compact', 'stop_visible', 'material_theme'}` all `True`.

- [ ] **Step 1: Write the failing validator/fixture updates**

Update `tests/support_build_reports.py` `qt_report()` `'checks'` to include `'material_theme': True`; update `tests/test_desktop_build.py`'s bad-checks parametrize entry to a 4-key dict; update `tests/test_qt_desktop.py`'s report fixture the same way. These fail until `validate_qt_report`, `_check_layout` and the self-test agree.

- [ ] **Step 2: Implement the wiring**

`spt_qt.py` `main()`: after `application = QApplication([])` add `apply_theme(application)` (import from `spt_desktop.ui_style`). `qt_self_test.self_test()`: after the `QApplication` line add `apply_theme(application)`; in `_check_layout`, before returning, add:

```python
require('QPushButton' in application.styleSheet(), 'Material theme stylesheet applied')
```

and include `'material_theme': True` in the returned dict. In `build_desktop.py` `validate_qt_report`, change the checks-set expectation to `{'layout_b_wide', 'layout_b_compact', 'stop_visible', 'material_theme'}`.

- [ ] **Step 3: Verify via CI**

Push; require `Windows Qt desktop` and the windows-build test jobs green at the new head (they run the self-test report fixtures and `validate_qt_report` paths).

- [ ] **Step 4: Commit**

```bash
git add spt_qt.py spt_desktop/qt_self_test.py build_desktop.py tests/support_build_reports.py tests/test_desktop_build.py tests/test_qt_desktop.py
git commit -m "feat(qt): gate GUI self-test on applied material theme"
```

### Task 3: Trim workspace.qss to scoped domain rules

**Files:**
- Modify: `resources/ui/workspace.qss`
- Test: `tests/test_qt_desktop.py`

**Interfaces:**
- Consumes: none (file text only).
- Produces: `workspace.qss` without generic control rules; `workspace-compact.qss` unchanged. Existing equality tests (central-widget stylesheet equals file text) keep passing unmodified.

- [ ] **Step 1: Write the failing guard test**

In `tests/test_qt_desktop.py`, add a text-level test on `resources/ui/workspace.qss`: assert no generic base rule remains (`'QPushButton {'`, `'QLineEdit {` in a base rule, `'QComboBox {'`, `'QPushButton:hover {'`, `'QPushButton:disabled {'`), and assert the domain selectors survive: `QPushButton[role="download"]`, `QPushButton[role="consolidation"]`, `QPushButton[role="generator"]`, `auditState="eligible"`, `auditState="blocked"`, `resumeState="eligible"`, `resumeState="blocked"`, `resultStatus="partial"`, `resultStatus="receipt"`, `panel="upload"`, `panel="dock"`, the `QPushButton:focus`/`QComboBox:focus` ring rules, and the `QListWidget::item` padding rule. Also assert `workspace-compact.qss` is byte-unchanged from the previous commit (read via `git show HEAD~1:resources/ui/workspace-compact.qss` is not needed — simply keep the file untouched and assert its two padding lines).

- [ ] **Step 2: Trim the file**

Delete from `resources/ui/workspace.qss`: the generic `QWidget#workspaceShell QPushButton, QWidget#workspaceShell QComboBox` chrome (colors/borders), generic `:hover`/`:pressed`/`:disabled` blocks, the generic `QLineEdit` block, and the `QListWidget` background/border/selection lines (keep `QListWidget::item` padding and the focus border rule). Re-add one geometry-only rule `QWidget#workspaceShell QPushButton, QWidget#workspaceShell QComboBox { padding: 5px 9px; }` so workspace control metrics match the pre-theme layout contracts (qt-material's fixed heights are stripped globally by `apply_theme`). Keep everything listing a `[role=]`, `[panel=]`, `[auditState=]`, `[resumeState=]`, `[resultStatus=]` selector, plus labels/cards/focus rings. Widget-level sheets still override the app theme, so the workspace domain look is unchanged where it is domain-owned; generic controls now render via qt-material.

- [ ] **Step 3: Verify via CI**

Push; require `Windows Qt desktop` green (both the plain and the `QT_SCALE_FACTOR=2` reflow steps — this is the wrapping-measurement gate for the Material control sizing).

- [ ] **Step 4: Commit**

```bash
git add resources/ui/workspace.qss tests/test_qt_desktop.py
git commit -m "refactor(qt): scope workspace styles to domain roles"
```

### Task 4: Bundle qt_material data in the frozen build

**Files:**
- Modify: `build_desktop.py` (`build_command`)
- Test: `tests/test_desktop_build.py`

**Interfaces:**
- Consumes: PyInstaller CLI flag `--collect-data <package>`.
- Produces: `build_command` containing `['--collect-data', 'qt_material']`.

- [ ] **Step 1: Write the failing test**

Extend `test_packaging_command_is_thin_windowed_and_explicit`: assert `['--collect-data', 'qt_material']` appears as a consecutive pair in `command`, and the `--exclude-module` set still excludes `playwright`, `openpyxl`, `pytest`, `uv`, `tkinter`.

- [ ] **Step 2: Implement**

In `build_desktop.py` `build_command`, after the `--add-binary` loop add:

```python
command.extend(['--collect-data', 'qt_material'])
```

- [ ] **Step 3: Verify via CI**

Push; the windows-build packaging jobs produce the EXE and run the frozen self-test, which now requires `'material_theme': True` — that is the bundled-data proof. Require the packaging job green at the new head.

- [ ] **Step 4: Commit**

```bash
git add build_desktop.py tests/test_desktop_build.py
git commit -m "build: bundle qt_material theme data in the frozen EXE"
```

### Task 5: Contracts, dev docs, tracker and PR

**Files:**
- Modify: `docs/contracts/desktop.md` (the workspace.qss paragraph)
- Modify: `docs/pengembangan.md` (desktop-Qt lock note)
- Modify: `docs/superpowers/specs/2027-01-01-qt-material-theme-design.md` (none — already committed), plan file stays
- Create: GitHub issue `feat: adopt qt-material light+blue theme` in `cepeter-job/spt-downloader` before opening the PR (tracker convention), labels: `ready-for-agent`
- Create: PR from `feat/qt-material-theme` to `main`, body per repo PR skill, closing the issue

**Interfaces:**
- Consumes: Tasks 1-4 heads.
- Produces: merged-ready PR with exact-head CI evidence.

- [ ] **Step 1: Update the desktop contract paragraph**

In `docs/contracts/desktop.md`, replace the "Edit the Qt workspace appearance..." paragraph: the app-wide base theme is qt-material `light_blue.xml` with brand primary `#0b66b4`, applied by `spt_desktop.ui_style.apply_theme` in the launcher and the GUI self-test; `workspace.qss` now owns only the scoped domain rules (cards, role/status colors, focus rings, compact overrides); source runs pick up QSS edits on restart and theme changes need the desktop-Qt lock; frozen builds embed both the QSS constants and the `qt_material` data, so the EXE needs a rebuild; the self-test gates the applied theme via the `material_theme` check.

- [ ] **Step 2: Update `docs/pengembangan.md`**

In the dev-environment section where `locks/desktop-qt-windows.txt` is described, state that the desktop-Qt lock is hand-maintained and now includes `qt-material`, `jinja2` and `markupsafe` (GUI-process only, worker never installs it); regeneration policy from `docs/python-314.md` still applies to the `update_locks` inputs only.

- [ ] **Step 3: Issue, PR, full CI**

Create the GitHub issue, push, open the PR (`gh pr create --base main`), require at the final head: `Windows Qt desktop`, the windows-build test matrix, the packaging jobs with frozen self-test and artifact readback, lock checks and lint all green; then request review. Merge only when the user says merge, per standing instruction.

- [ ] **Step 4: Commit**

```bash
git add docs/contracts/desktop.md docs/pengembangan.md
git commit -m "docs: record qt-material theme ownership and desktop-Qt lock pins"
```
