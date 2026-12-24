<a id="panduan-pengembangan-uiux-spt-downloader"></a>
# SPT Downloader UI/UX development guide

**Owner decision, 12 October 2026:** use design **B**, keep **Tkinter/ttk**, and prioritize understandable process and results before adding features. Interface language should feel like guidance from a coworker, not a machine log or technical document.

For existing features, remaining open boundaries and per-commit evidence, use the
[21 October UI/UX baseline](baseline-2026-10-21.md). This page holds design direction
and the Tkinter mapping; interaction patterns, copy and checklists live on their
own pages. Old snapshots and reports remain history, not approval to rebuild
features or restore footers that were removed.

<a id="mulai-dari-sini"></a>
## Start here

| Need | Read |
| --- | --- |
| Determine existing features and next work | [Active baseline 21 October 2026](baseline-2026-10-21.md) |
| Review dialog results and performance | [Phase 2](../superpowers/reports/2026-10-20-ui-b-phase2-evidence.md) and [PR #58: numbers and measurement limits](../superpowers/reports/2026-10-21-phase2-performance-evidence.md) |
| Trace the stage-1 design rationale | [Historical B-TK-1 spec](../superpowers/specs/2026-10-13-magicpath-b-tkinter-design.md); reconcile with the active baseline first |
| Write titles, buttons, hints or failure messages | [Interface language](bahasa-antarmuka.md) |
| Add screens or change process and results | [Screen and status patterns](pola-dan-status.md) |
| Prepare a new feature, PR review and testing | [Feature checklist and template](checklist-fitur.md) |

This guide complements [AGENTS.md](../../AGENTS.md), [architecture](../arsitektur.md), and the repo development guide. If a mockup conflicts with safety or data-completeness checks, fix the mockup, do not weaken the checks. Code and tests prove baseline behavior; changes the owner deliberately requested must be recorded, not erased by old design.

<a id="1-bentuk-aplikasi-yang-dipilih"></a>
## 1. Selected application form

B is a single work screen, not a wizard that adds pages. The main window has an action column with **Download SPT** and a direct button for every tool, beside an information/progress column. No NPWP or tax year field is shown on the main window. **Download SPT** opens a scope dialog that asks for and validates NPWP and tax year before the download starts. After the inventory is found, a dialog explicitly asks for SPT selections before details are fetched. A replacement dialog appears if needed before publication. The stage, NPWP/year summary, progress and results stay easy to find in the information/progress column.

Settings remains a separate dialog in the Tkinter implementation. Selection and replacement use the existing native dialogs. Login, CAPTCHA and additional verification still happen in the application-owned browser. Do not imitate the portal login form inside the application.

On wide windows, the action column sits on the left and information/progress on the right. When space narrows, stack the action column above the information/progress column. Do not hide the active NPWP/year, shrink text so everything fits, or add navigation just to imitate a web dashboard. Use vertical scrolling if needed.

**Not included yet:** multi-NPWP queue, parallel downloads, history, GUI resume, new location picker, dark mode and toolkit migration. Those features need separate requirements and decisions. SPT selection and PDFs already supported are not new features in this redesign. **Already available:** `DOM` / `JSON` detail source choice. A new desktop profile or a missing/invalid source preference uses `json-first`; a valid stored value, including DOM, is kept. The CLI/library default without the option stays DOM. This mode is not a promise that every format always uses JSON or is faster.

<a id="2-urutan-prioritas"></a>
## 2. Priority order

First, users must know what is happening, when they need to act, whether results are complete, and what they can do after a failure. Second, tidy the forms, selection/replacement dialogs, Settings, keyboard focus and small windows. Third, measure performance and accessibility on Windows. New features are discussed after important issues in that flow are closed.

An attractive appearance is not enough to call the work done. Design success measure: users can complete the task and explain the result correctly without reading developer documentation.

<a id="3-batas-teknis-yang-harus-tetap"></a>
## 3. Technical boundaries that must remain

The GUI stays thin and updates widgets only on the main thread. Browser, Excel
and PDF work lives in the worker; the controller validates status and result
locations. Friendlier layout or wording must not weaken scope validation,
consent, deadlines, Stop or process ownership.

Detailed references are maintained by one topic owner:

- [Screen/status patterns](pola-dan-status.md): literal input, search vs sort, focus,
  dialog decisions, COMPLETE/PARTIAL, and Settings with a fixed Satu origin.
- [Backend contract](../arsitektur.md): identity/provenance, exit codes, number
  sources, period/model workbooks, verified PDFs, resume and rollback.
- [AGENTS.md](../../AGENTS.md): access limits, privacy and execution environment.

Always fix a mockup that violates these contracts, rather than changing guards
to fit the mockup. A 99% figure, old success events, PDF metadata or a dialog
closure must not be interpreted as new success/consent.

<a id="4-cara-memetakan-desain-ke-tkinterttk"></a>
## 4. How to map the design to Tkinter/ttk

Use `ttk.Entry`, readonly `ttk.Combobox`, `ttk.Checkbutton`, `ttk.Button`, `ttk.Progressbar`, `ttk.Treeview` with scrollbars, and `Toplevel`. Keep the native Windows title bar. Do not draw the whole interface on a Canvas just to match screenshots. A Canvas may be a viewport for a frame containing native widgets.

Group repeated patterns, rather than creating an abstraction for every label. B-TK-1 separates presentation state, text catalog, style/layout and view responsibilities. In slice 1, `spt_desktop/ui_state.py`, `ui_copy.py`, `ui_theme.py`, and `ui_views.py` were added. Those modules do not mean all next-stage patterns/statuses are done. Keep `App(root, workspace, controller=None)` and the controller consent API. Do not change the worker allowlist just to add GUI text.

The text catalog uses stable IDs such as `download.complete.title`, not the text itself as the key. Named placeholders, for example `{processed}`, `{total}`, and `{verified}`, are checked before formatting. Avoid concatenating sentence fragments. An unknown value is not zero. If an event provides no detailed cause, use a safe generic message rather than guessing from the exception.

Keep using `after()` and the existing event flow. Do not add wait loops, sleeps, workbook parsing or browser processes to callbacks. The baseline 100 ms polling and 128-event queue are not a reason to re-render the whole screen on every event. Consent uses private messages; record lists are not moved to stdout. References: [baseline controller](https://github.com/cepeter-job/spt-downloader/blob/ecbd9878aa732a379ba94ef848764f9815445003/spt_desktop/controller.py), [Tkinter 3.14](https://docs.python.org/3.14/library/tkinter.html#threading-model).

<a id="5-fondasi-visual"></a>
## 5. Visual foundation

| Element | Design B reference |
| --- | --- |
| Windows typography | Segoe UI or Tk named fonts. Do not bundle fonts from design assets. |
| Design sizes | Title 24/32, subtitle 18/26, body 14/22, note 12/18; point/DIP mapping is tested. |
| Spacing | 4, 8, 12, 16, 24, 32 DIP. |
| Controls | Target 40–44 DIP, following native font height and padding. |
| Corners | Controls 4, panels 8; native theme matters more than absolute pixel match. |
| Colors | Action `#0F6CBD`, text `#182230`, secondary `#526173`, warning `#854D0E`, failure `#B42318`. |
| Focus | Clearly visible; High Contrast follows system colors. |

Tokens are a shared reference, not new hex values copied freely. Inter in a preview does not guarantee the same metrics as Segoe UI. If a label does not fit, fix the layout rather than shrinking letters or cutting meaning. Owner-specific text stays intact and may wrap.

Visual targets: body text at least 4.5:1, large text and relevant components/focus 3:1, text enlargement up to 200%. These are design references, not a native compliance certificate. Reference: [WCAG 2.2](https://www.w3.org/TR/WCAG22/). Windows testing covers keyboard, Narrator/NVDA, High Contrast, cross-monitor DPI and focus order. Geometry targets and performance budgets remain distinct from measured results. PR #58 provides synthetic evidence for filter, opening, cancellation and screenshots; full-size 200%, screen readers and High Contrast are not yet accepted.

<a id="6-sumber-desain-dan-pengelolaan-revisi"></a>
## 6. Design source and revision management

[MagicPath B](https://designs.magicpath.ai/v1/warmly-meadow-4315), component `460285747178659840` revision `460301118992445440`, is the visual structure reference. A/C are comparison archives. That B prototype does not yet include the latest selection/replacement and still has old sentences about all periods/PDFs; use the B-TK-1 corrections, do not downgrade product behavior to match it.

Figma/Penpot is optional, not a requirement to continue work. The B-copy-2 package and 36 mockups are historical references that need alignment for the latest screens. SVG is not a replacement for component instances or bindings; a successful prototype build is not proof the Tkinter application is tested.

Owner-locked text, `app.bugreport` and the prohibition on restoring `app.credit` follow the [language guide](bahasa-antarmuka.md#teks-khusus-yang-tidak-diganti). General style rules do not remove words that were requested and test-contracted.

Every change records the reason, affected copy IDs/screens, trigger conditions, data source, button action, checks run, and evidence not yet available. Update docs/assets with the implementation. When the codebase changes, pin the commit and re-check App/controller/interaction/worker/output/runtime and consent/text tests.

<a id="7-syarat-sebelum-implementasi"></a>
## 7. Requirements before implementation

Start from the delta against the [active baseline](baseline-2026-10-21.md), then use
the [feature and PR checklist](checklist-fitur.md). Distinguish behavior changes, copy,
layout and required evidence; do not ask for re-implementation of completed stages.
Documentation changes do not authorize merge or deployment.

Execution limits follow [AGENTS.md](../../AGENTS.md#verification); setup and test
procedures follow [development](../pengembangan.md). Document/source checks are
not new evidence for screenshots, accessibility, performance or real accounts.

