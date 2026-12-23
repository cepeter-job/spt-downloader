<a id="checkbox-pilihan-cepat-spt"></a>
# SPT quick-selection checkboxes

Operator request: four checkboxes above the selection table, with PPh Potput
covering PPh Pasal 21/26 and PPh Unifikasi. The operator approves combinations of
Pemb. Terakhir with PPh Potput and/or PPN.

- The dialog starts empty. All selects every visible row and
  clears the previous amendment/category mode; unchecking All empties the selection.
- Pemb. Terakhir without a category selects the highest-numbered amendment model
  for each source type/Masa/year, or Normal if there is no amendment.
  With categories, that rule is applied to the union of checked categories.
  Unchecking it restores all active category models; without categories, it empties.
- PPh Potput and PPN can be combined. Selecting a category after All narrows
  the scope to that category. Unchecking the last category empties the selection.
- Manual selection remains available and clears the quick-selection mode indicator.
  Sorting only changes the display. Search changes clear the selection and
  all checkboxes, without sending consent or automatically reselecting.
- All/categories touch only visible rows. Amendment ranking is computed from the
  complete inventory before intersection with search results; hiding the
  latest amendment does not make Normal/old amendments the latest.

Group identity uses the full type caption case-insensitively and Masa meaning
from recognized source syntax. One-month codes and matching month/year captions
share a decision key; Badan recognizes January-December codes,
January-December captions and four-digit years as one annual Masa. Month numbers
without a year require a valid explicit source year or the same job's year
snapshot. Year contradictions require manual selection for both group candidates;
Masa ranges and unknown Masa remain manual. Do not group by the
display caption `Tahunan`/month name, filing date or ID. All source text
stays literal and is not rewritten. Recognized models are Normal,
Pembetulan N, Pembetulan ke-N and Amendment N, without substring guessing.
Numbers are compared by length/decimal after leading zeros to
avoid unbounded integer conversion. All records with the same highest
rank stay selected, including duplicates with different IDs. Groups
with unknown models or ineligible type/Masa/year still require
manual selection, with a notice; All can still select them.

Checkboxes send no IPC. Confirmation remains the Sedot SPT terpilih button,
sending only visible literal IDs in inventory order. Stop, stale request/job,
empty inventory, publication and MPN still use existing gates.
Controls must stay readable in the compact dialog and use native Tk controls.

Behavior tests and source/frozen self-tests run only on GitHub runners.
Temporary probes provide baseline RED and candidate GREEN evidence, then are removed
before the final full CI. Production workflows, coverage, dependencies and worker
allowlist remain intact. Pre-merge review includes predecessor PR #173: the
MPN reference acquisition/custody owners and their tests are not changed by this quick selection.

