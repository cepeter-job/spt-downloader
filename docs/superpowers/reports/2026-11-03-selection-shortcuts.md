<a id="pilihan-cepat-spt"></a>
# SPT quick selection

Four checkboxes above the list: All, Pemb. Terakhir, PPh Potput and PPN.
The operator approves combinations of category and amendment modifier. Initial
selection stays empty and new details are fetched after explicit confirmation.

The implementation changes only the stdlib/Tk GUI, copy, synthetic self-tests and docs.
Model ranking uses the full inventory and the Masa/year meaning proven by supported
source code/caption syntax; source values, models and IDs are not rewritten.
Numeric ranking keeps
amendment 10 > 2, leading-zero ties keep distinct IDs and Normal as fallback.
Unknown models make a group require manual selection. All presets are
intersected with visible rows; search changes clear selection/presets.
Manual selection replaces presets and sorting preserves selection.

<a id="bukti-runner"></a>
## Runner evidence

- Baseline main `97f5784d988724420a9e744599c43e04d76ad2ca`, including PR #173.
  Main push run `41504216464` completed successfully.
- Test-first head `d92cb62dd20d549bfa99f47c14a473e43ff9960f`, run
  `41561796144` attempt1: 123 old tests passed; exactly 24 new tests failed because
  the controls did not exist yet. Artifact `13197375659` was downloaded and re-read:
  SHA256 `75356210629886d8bfeae9371d68ab196df236c1f09ec81c51491d57c40c730a`.
- Initial candidate `675005f1231bcee04f700c49db12d2c89d5bce45`, run
  `41562392354` attempt1: 149 cases passed (26 new, 123 old), zero failures/errors/skips.
  Artifact `13198395524` downloaded/re-read, SHA256
  `63dae8d10748b63c451c27b90b23a4630674d49167aead0f6558de39f59beef6`.
  Final head/full CI recorded in the PR. Additional cases cover null/unknown models and
  Pembetulan0, plus reflow when notifications change.
- Follow-up review found that one Masa period's code and caption can differ.
  RED probe `41565629114` on head `21446a9a294036a6876aa2f774ed1299a703fb48`
  proved three failures: monthly alias, annual alias, and ineligible Masa/year.
  The fix uses recognized Masa meaning, preserves the source,
  and rejects Masa ranges and year conflicts. Initial CI `41563209425` also
  found the literal copy catalog did not yet contain six new keys; standalone
  expectations were added for the deliberate UI change, without removing old checks.
- GREEN alias/copy on head `c8831552f1829c3ea5a906179528ac668b5cc46b`, run
  `41566137845` attempt1: all 189 cases passed, zero failures/errors/skips.
  Artifact `13199276395` downloaded/re-read, SHA256
  `822100ee0a9d094bb140f1ef85a7fa57bb6003ce109547813339a636c0e8bd60`.
  RED alias artifact `13198641645` contains 9 cases with exactly 3 expected
  failures, SHA256 `5643ae6f9c5610d21496c6f67542a6e46271bc0c130c9e94aa2125dcf649d942`.
  One additional final case checks month numbers with a valid job snapshot
  and refusal when the year is not yet bound. Final full head/run stays in the PR.
- Source/frozen self-test runs the actual Tk checkboxes: All, latest,
  Potput+PPN combination, sends no early consent, clear, and preserves
  sorting and literal IDs. Report adds `selection_shortcuts_control`.
- Temporary probes were removed before the final PR CI. Production workflows, dependencies,
  coverage, worker allowlist, controller and worker were not changed.

<a id="review-interaksi"></a>
## Interaction review

Other-session predecessor PR #173 added bounded owned reference acquisition to
MPN. The reviewed owners are `validate_mpn`, Accounting observer/capture,
`AccountingUI._acquire_reference`, `_prepare_header_catalog`, `_bind_header` and
`detail_pages`, along with failure/cleanup/provenance tests. This change does not
touch them. The GUI selection reply field remains `selected_ids`, in original
inventory order, so the latest filter adds no MPN capture,
reference GET, source/native, PDF, publication or completion permission. PR #170 date
clear and #167 validator/controller/resource also remain intact.

When the PR was opened, main moved to `920ca01f5d811064e659d503159f89699408f4a8`
via PR #174. The `coretax_transport.system_ca_manager` wrapper, CLI and desktop
entry/cleanup, resource allowlist53 and native TLS tests were studied before
merging the baseline. The only conflict was two new AGENTS paragraphs at the
same location; both contracts were retained. All trust and MPN source/tests are
identical to the new main; final CI tests that combination. The checkboxes remain
GUI-only and change neither the trust environment nor worker processes.

All pytest/product imports/Tk/build/EXE run on GitHub runners; locally only
source/AST/Git and ZIP/JSON/hash inspection. Synthetic and package evidence does
not prove live Coretax account acceptance or operator Excel interaction.

