<a id="teks-antarmuka-dari-xml-developer-saja"></a>
# Interface text from XML (developers only)

Desktop presentation text lives in [`resources/ui/id-ID.xml`](../../resources/ui/id-ID.xml).
This is the **source edited by developers** through a local repository or GitHub
PR. EXE users cannot change text, reload XML, or override bundled text.

<a id="cakupan"></a>
## Scope

The catalog manages text in `spt_desktop/ui_views.py`, `spt_desktop/app.py`,
the `spt_gui.py` startup dialog, `spt_qt.py`, and `spt_desktop/qt_*.py`,
including:

- Main form, status and stages, buttons, table labels, SPT selection, and
  overwrite confirmation.
- **Pengaturan** (Settings), browser/mode labels, login storage, update notifications.
- **Dashboard penyimpanan job** (Job storage dashboard), pruning of old COMPLETE jobs, selection and
  deletion confirmation for PARTIAL/failed jobs, failures and their result
  messages.
- Text containing dynamic numbers/values (job count, MiB, NPWP, tax year).

**Deliberately out of scope:** Coretax source code also used for parsing, month
names used to identify masa, COMPLETE/PARTIAL status/enums as data, the
`msedge`/`chrome` browser values used as backend choices, exact portal option
values and code-to-label mappings, job IDs, tax data, and messages received
from worker/controller as protocol and diagnostic data. The Qt browser
dropdown displays catalog labels `settings.browser.edge` and
`settings.browser.chrome` while retaining `msedge`/`chrome` as item data.
Messages shown for setup, authentication, SPT/MPN/faktur progress, consent,
results, and failures now use XML IDs `worker.*` or
`download.blocked.coretax_language`. Presentation code stays in
`spt_desktop/event_messages.py`; the old worker fallback is used only for
correct classification at the producer boundary. Old events without codes remain
compatible; unknown codes are refused, and new unmapped producer messages show
the generic XML message. Counters and Python versions use bound parameters; the
worker does not read XML. CLI and diagnostics remain separate. Editing XML must
not change consent decisions, deletion rules, or scraping success.

<a id="mengubah-teks"></a>
## Changing text

1. Edit the contents of `<string id="...">...</string>`. **Do not change or
   remove the ID.**
2. Escape `&` as `&amp;` and `<` as `&lt;`. Newlines inside a value are part of
   the displayed text.
3. For dynamic text such as `{total}`, `{removed}`, `{value1}`, and `{value2}`,
   keep the existing placeholders. Placeholder names and counts are governed by
   `spt_desktop/ui_text_schema.py` and validated before build. Do not put format
   specifiers such as `{value1:.2f}`.
4. Open a PR. CI must pass portable, Windows, audit, and EXE self-test.
   **Wording-only value changes do not require updating literal test
   expectations.** Tests match widget text and self-test results against the
   compiled XML values. ID or placeholder replacement, invalid XML, widget
   removal, and functional regressions can still fail CI. Deletion-consent text
   and safety messages must still be reviewed substantively in review, even
   though they are not locked to specific sentences.

`copy_text(key, **values)` still handles static strings and three old numeric
templates with strict checks: `selection.summary`,
`overwrite.files_count`, `download.details.body`. `format_text(key, **values)`
serves dynamic presentation text with a named-parameter list restricted by
`DISPLAY_PARAMETERS`; value types are only `str` or `int` (not `bool`).
Parameters are computed and formatted in Python before entering the template
when they need special decimal display.

<a id="alur-build"></a>
## Build flow

- In a developer checkout, `spt_desktop/ui_copy.py` reads the repo XML.
- On Windows build, `build_desktop.py` runs the
  `scripts/compile_ui_copy.py` generator. The generator validates XML and rejects
  static IDs that the application still references but that are missing from the
  catalog.
- The generator writes `spt_desktop/_ui_copy_generated.py` (Git-ignored).
  PyInstaller bundles the generated constants into the `--onefile` EXE.
- When running in the frozen EXE, the UI uses the internal Python constants,
  **not XML on the user's filesystem**.

For synthetic checks: `tests/test_desktop_ui_copy.py`,
`tests/test_desktop_ui_xml.py`, and `tests/test_desktop_ui_full_catalog.py`.
All product runtime/tests remain executed on GitHub runners per the
[repository rules](../../AGENTS.md).

Track follow-up in [issue #302](https://github.com/cepeter-job/spt-downloader/issues/302).

