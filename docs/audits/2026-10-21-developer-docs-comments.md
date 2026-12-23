<a id="audit-dokumentasi-pengembangan-dan-komentar-kode--21-oktober-2026"></a>
<a id="audit-dokumentasi-pengembangan-dan-komentar-kode-21-oktober-2026"></a>
# Developer documentation and code comment audit — 21 October 2026

[Back to documentation](../README.md) · [Code map](../peta-kode.md)

<a id="basis-dan-cakupan"></a>
## Basis and scope

The audit used `main` at `310ba143b1f3eb9739a29620ce3931e82fa5fd14`, after the
PR #66 consolidation. The review covered the README, documentation index,
development guide, Python policy, architecture, CI/release, and the
implementation and tests referenced by those guides. When the audit began,
PR #67 was handling login fixtures; those fixture changes were outside this
audit's scope.

When [PR #68](https://github.com/cepeter-job/spt-downloader/pull/68) was
published, PR #67 had already merged into
`3b86549fba893c7307046fa0c3cdcf7801e4c01c`. The documentation branch was aligned
with that main; the diff against main remained documentation and comments only.
The audit findings basis above is retained.

The active guides already document most data and safety contracts. Corrections
focused on outdated instructions and on the relationship between the guides
and the functions actually executed. Specifications, benchmarks, and historical
acceptance reports are retained as evidence at their respective revisions.

<a id="temuan-dan-perubahan"></a>
## Findings and changes

| Baseline finding | Impact on contributors | Change made |
| --- | --- | --- |
| README still mentioned Python 3.14 setup; the artifact example did not yet include the attempt suffix used by the workflow. | The migration steps and which artifact to select were unclear. | README points to the production Python policy and full artifact names; selection includes run/attempt and artifact ID. |
| The guides stated the GitHub-runner-only boundary, but the main flow went straight to local testing/building. | Readers could follow examples in environments not permitted by AGENTS.md. | [Development](../pengembangan.md) puts PR, checks, run, and dispatch first; environment/test/build commands become runner reference. |
| The artifact and lock-update guides did not sufficiently distinguish local file inspection from helpers that import the product. | A verifier or updater could be mistaken for a source check permitted to run locally. | [CI/release](../ci-dan-rilis.md) and [Python policy](../python-314.md) explain runner and interpreter context; hash/metadata remain distinguished from execution. |
| The module map did not yet cover some evidence owners and did not connect functions to flows/tests. | Contributors had to trace many files before knowing where to change, especially the GUI/worker boundary and the two publication stages. | [Architecture](../arsitektur.md) completes module owners; [code map](../peta-kode.md) connects entry points, functions, data shapes, and tests. |
| The reasons behind some important branches were still implicit or explained only in English comments. | A refactor risked misunderstanding fallback, completeness, Stop, file/process ownership, or shard scope. | Indonesian-language `#` comments explain selected invariants in capture/export, desktop, and CI helpers. |

<a id="batas-perubahan-kode"></a>
## Code change limits

Changes to Python files are `#` comments only. Docstrings, signatures, imports,
default values, algorithms, schemas, exceptions, and commands remain the same.
There are no changes to fixtures, dependencies, template resources, or workflows.
Comments were chosen to explain intent and reasons, not to translate every line
of code.

AST structure and non-comment token checks compared the changed files with the
baseline without importing product modules. This equivalence proves the scope
of source edits; it is not proof that pytest, browser, GUI, build, or live
acceptance were run. Comments in `.py` still trigger the full CI path, and worker
resource byte changes still alter the source fingerprint.

<a id="verifikasi-dan-pemeliharaan"></a>
## Verification and maintenance

Review checked function/test name matches, local paths and anchors, pins and
artifact forms against the source, and `git diff --check`. Candidate CI results
must be read on the PR/run containing these changes; baseline run results or old
reports are not inherited as candidate evidence. Distinguish the PR head SHA
from the merge SHA checked out by the workflow, and record the attempt number.

Source checks on 21 Python files confirmed that AST, non-comment tokens, and all
non-comment lines are identical to the baseline. Link checks covered 265 local
paths/anchors across nine changed documents. Independent review clarified one
comment in the JSON observation notes: `request_json` still stores limited
request metadata; what is not retained in that note is the driver
request/response object and the response body bytes.

If the contract changes again, update the topic owner guide, the affected
function map, and the comments explaining those invariants in the same PR. Do
not update historical snapshots to make them look like the latest version's
results.

