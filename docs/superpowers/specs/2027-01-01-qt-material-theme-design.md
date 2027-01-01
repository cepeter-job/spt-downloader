# qt-material theme adoption (light + brand blue) — design

Date: 2027-01-01. Builds on PR #712 (`workspace.qss` extraction, `origin/main` head `4a46d2ca`).

## Intent

Adopt [qt-material](https://qt-material.readthedocs.io) as the desktop app's
active style theme: light mode, blue primary. The Material system owns the
generic look of controls app-wide (workspace, dialogs, menus, message boxes).
The workspace keeps only its scoped domain rules.

## Why

- One coherent Material design system instead of hand-grown QSS for every control.
- Dialogs (Settings, Audit Program, KKP, Resume pickers) currently inherit bare
  native styling; the theme gives them the same look as the workspace.
- qt-material 2.17 is pure Python, depends only on Jinja2, and supports
  PySide6-essentials 6.12.1 on Python 3.14 (verified against the 2.17 wheel).

## Goals

- App-wide Material light theme with brand blue `#0b66b4` as primary
  (matching the current download-button blue), applied in source and frozen runs.
- Workspace keeps domain semantics: `role="download"|"consolidation"`,
  `auditState`/`resumeState` gates, `resultStatus` chips, upload panel, card frames.
- Frozen GUI self-test proves the theme (and its bundled data) loads in the EXE.
- Worker isolation untouched: no new worker dependency, no new inherited env vars.

## Non-goals

- No dark-mode toggle or theme switcher UI.
- No change to widget placement, reflow thresholds, or wrapping behavior.
- No change to presentation copy (`resources/ui/id-ID.xml`).
- No re-export or dependency-model changes in the worker lock chain.

## Anti-goals (failure even if it technically works)

- Broken horizontal wrapping/placement self-test measurements.
- Editable runtime style overrides in the frozen EXE.
- Roboto forced over the system font (the Qt view owns font adjustments
  relative to the system font).
- `QTMATERIAL_*` variables reaching the worker process.

## Constraints

- Dependencies are pinned with hashes. The GUI Qt lock
  `locks/desktop-qt-windows.txt` is hand-maintained (not in
  `scripts/update_locks.LOCK_INPUTS`); CI syncs it for the dev-Qt and packaging
  environments. Worker does not install this lock.
- `build_desktop.py` freezes stylesheets as Python constants
  (`spt_desktop/_ui_style_generated.py`); the EXE needs a rebuild for style
  edits. No editable runtime style loading.
- GUI self-tests use explicit `require(condition, fixed_description)`, never
  `assert`; `build_desktop.validate_qt_report` enforces the exact set of
  self-test check keys.
- `qt_material` must be imported after a PySide binding is in `sys.modules`,
  or its Qt bindings silently do not load. Keep the import lazy, inside the
  apply function, after `QApplication` exists.
- `qt_material.get_theme` writes `QTMATERIAL_*` and color values into the GUI
  process environment. The worker env allowlist
  (`spt_desktop/runtime._OS_ENV_ALLOWLIST`) already excludes them.
- PyInstaller `--onefile` does not collect non-Python package data
  (theme XMLs, `material.qss.template`, fonts) from imports alone; the build
  must collect `qt_material` data explicitly.

## Approaches

1. **Layered** — qt-material under the existing workspace.qss. Rejected by the
   partner: workspace keeps full generic-control styling, so the Material look
   would show only in dialogs.
2. **Full restyle (chosen)** — qt-material drives all generic controls;
   workspace.qss shrinks to scoped domain rules. Partner picked this.
3. **No new dependency** — hand-extend workspace.qss to look Material.
   Rejected: no system behind it, grows hand CSS, no dialog coverage.

## Design

1. **Locks** — add to `locks/desktop-qt-windows.txt` (with sha256 hashes,
   matching its existing style):
   - `qt-material==2.17`
   - `jinja2==<current pinned release>`
   - `markupsafe==<current pinned release>` (Windows wheel, binary allowed)
   Header comment stays accurate: Qt GUI stack lock, worker does not install it.

2. **Theme entry point** — extend `spt_desktop/ui_style.py`:

   ```python
   def apply_theme(application):
       from qt_material import apply_stylesheet
       apply_stylesheet(
           application,
           theme='light_blue.xml',
           extra={
               'primaryColor': '#0b66b4',
               'font_family': f'"{application.font().family()}"',
               'density_scale': '0',
           },
       )
   ```

   - `light_blue.xml` is the stock light+blue theme; `primaryColor` override
     keeps the brand blue so existing role/status colors sit beside the same blue.
   - `font_family` passes the system default font into the generated QSS, so
     text metrics (and the wrapping measurements they drive) do not shift to
     Roboto. Roboto fonts still register harmlessly.
   - Lazy import inside the function keeps `qt_material` out of module import
     order hazards and out of every environment that never applies a theme.

3. **Call sites** — `spt_qt.py` `main()` applies the theme right after
   `QApplication([]); `spt_desktop/qt_self_test.py` `self_test()` applies it
   before layout checks and gains a gate:

   ```python
   require('QPushButton' in application.styleSheet(),
           'Material theme stylesheet applied')
   ```

   The new check key joins `checks` in the frozen report; update
   `build_desktop.validate_qt_report` expected `checks` set accordingly, plus
   any report consumers pinned to the key set.

4. **workspace.qss trim** — drop generic control rules that qt-material now
   owns: the `QPushButton`/`QComboBox` base, hover, pressed, disabled rules,
   generic `QLineEdit` and `QListWidget` background/border rules. Keep:
   - card `QFrame[panel=...]` frames and the upload panel,
   - role colors (`download`, `consolidation`, `generator` text-align/weight)
     with their hover/pressed/disabled states,
   - `auditState`/`resumeState` eligible/blocked rules,
   - `resultStatus` chips,
   - focus rings (visible keyboard focus stays guaranteed),
   - `QListWidget` selection and item padding (row readability),
   - `workspace-compact.qss` unchanged (padding overrides protect wrapping).
   Central-widget stylesheet keeps exactly the file text, so the
   `styleSheet()` equality tests stay green.

5. **Packaging** — `build_desktop.py` `build_command` adds
   `--collect-data qt_material` (themes, `material.qss.template`, fonts).
   Jinja2/MarkupSafe are collected through normal import analysis. The
   `--exclude-module` list is unchanged. The frozen self-test theme gate from
   step 3 is the evidence that bundling worked.

6. **Docs** — update `docs/contracts/desktop.md` (theme paragraph: qt-material
   base, remaining scoped rules, edit/rebuild cycle), `docs/pengembangan.md`
   (desktop-qt lock now carries qt-material/jinja2/markupsafe). AGENTS.md
   desktop boundaries unchanged (no new boundary).

7. **Tests** (GitHub runners only, per verification contract):
   - unit: `apply_theme` produces an app stylesheet containing `#0b66b4` and the
     system font family; workspace.qss no longer contains generic
     `QPushButton`/`QLineEdit` base rules (guards the trim);
   - locks: `locks/desktop-qt-windows.txt` contains pinned `qt-material`,
     `jinja2`, `markupsafe` with sha256 hashes;
   - existing `styleSheet()` equality tests keep passing unchanged;
   - existing source and frozen GUI self-test suites must stay green (geometry
     gates are the wrapping-measurement guard).

## Residual risks

- **Visual drift in the workspace**: generic buttons change shape slightly
  (Material elevation, radius). Mitigation: padding rules kept, density 0,
  system font; CI geometry gates decide.
- **qt-material import order**: guarded by the lazy import and the self-test
  theme gate.
- **EXE size**: qt-material + Roboto fonts add roughly 2 MB; acceptable for
  the onefile artifact.
- **Upstream churn**: 2.17 pinned with hashes; upgrades are a reviewed lock
  change, not silent.

## Open during implementation (builder's calls unless overridden)

- Exact `jinja2`/`markupsafe` pins (latest at implementation time).
- Whether the focus-ring rules stay in workspace.qss or move to a theme
  `css_file` append (default: keep in workspace.qss).
