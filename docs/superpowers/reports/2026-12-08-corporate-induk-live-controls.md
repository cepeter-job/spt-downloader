# Induk live v9 corrections — #385

## Verified baseline and source

Main f7a2d75: 3/3 records native JSON; both Normal records 26/27 reviewed
slots, Amendment 18/27. All D11 gates refused rate_wrapper_count.
Amendment additionally refused amendment_structure and had missing
IsIncomeSolely with original IsIncomeUnder numeric 0. Both source tables
and unrelated worksheets matched the prior baseline.

Re-read the static CIT provider over the office connection, decode Brotli,
and verify the full original reviewed SHA-256
cf75194244f31615e63b0b4ebe6497a85da088005b8574feb5d743a7ec874239.
MAIN also verified against its reviewed digest. No business requests,
private source values or identifiers were copied. Character offsets in
the decoded CIT source:

- 2900459: static D11 name/id TaxRate, optionLabel CodeDescription and
  optionValue Code; 2931392: direct p-dropdown element 220; 2950900:
  options and original TaxRate form control. This is not ui-dropdown.
- 2802573: initial solely null; 2812143: original solely setter;
  2825020–2825940: under change clears solely and only loose equality to
  1 activates the solely reset. Missing (undefined) cannot equal 1.
  Admit missing solely only for v9 submitted Amendment with original
  numeric IsIncomeUnder=0 and all existing amount/callback fixed points.
  Evidence retains type missing, never rewrites it as null.
- 2768705: tN conditional child instantiates p-checkbox with binary true,
  disabled true and ReplacementPrevious form control. 2915468:
  checkbox-up and exact replacement label; 2934567: child is in F18a
  row. 2954244: non-Normal ngIf controls that child. Earlier reports
  incorrectly treated its constants as unused. F18a/b numeric controls
  have separate ownership. Visible disabled Amendment checkbox plus both
  original false flags proves a displayed Tidak; absent Normal checkbox
  plus both false flags proves a bound blank. Unknown structure never
  fabricates either result and does not block proved F18 amounts.

## Contract

New v9 exact reviewed tuple only; canonical extension proof, original
source and consumer contract, typed provenance, lifetime, and legacy
v1–v8 replay preserved. Direct rate owner still requires original passive
catalogue, provider receipt and exact option code/snapshot. Small Normal
has no passive catalogue: leave D11 unbound; do not fetch or guess.
F18 arithmetic unchanged; active or unknown replacement flags unsupported.
Additional finite diagnostics distinguish option binding, F18 ownership
and replacement disposition. Synthetic browser and original-source
regressions; no local product execution. Live activation unverified until
merged-main acceptance. L11-B and DOM scope unchanged.
