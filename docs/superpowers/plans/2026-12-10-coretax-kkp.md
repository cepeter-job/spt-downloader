# Coretax KKP Generator implementation plan

The Tools window accepts an exact pinned-components case URL, a tax-year period
and five optional tax categories. A visible or background worker uses the
configured browser and Satu Kemenkeu account. It inspects the working-paper
frame, loads the options and binds the case and taxpayer before any creation.

- [x] Add synthetic tests for period expansion, exact case URLs, duplicate
  refusal and a confirmed batch that stops after the first uncertain creation.
- [x] Add the KKP plan and worker. Require exact live selectors and options,
  private preview consent, complete result snapshots, one click per new row
  and exact one-row reconciliation before continuing.
- [x] Add the desktop window and wire the existing owned process, stop path,
  private interactions and frozen resource gates. Keep the final confirmation
  disabled until the complete batch preview and status for each row are shown.
- [x] Update AGENTS and the architecture contract and verify source locally.
- [ ] Exercise runtime and packaging through the approved GitHub runner route.

The live inspection established the closing-conference frame, visible
dropdown/form bindings and the result table shape. A production write was
outside the inspection. Synthetic acceptance must cover unknown success,
duplicates, changed grids and cancellation before a subsequent click.
