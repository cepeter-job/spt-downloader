# Induk C2/C3/E16 callback fixed points ? #385

Current decoded CIT provider SHA-256 cf75194244f31615e63b0b4ebe6497a85da088005b8574feb5d743a7ec874239,
with the same reviewed MAIN/VENDOR tuple as the D11 report. Original parent
L4/L13C inputs are assigned around 2667122 and 2668395. Parent Rupiah
route selection is at 2658950; main form initialization and ngOnChanges at
2809350?2811200. Original fields are patched at 2812233?2812367 and
2813512; L4 input callbacks at 2820661?2821255; C2 selector subscription
at 2826266?2826688; E16 unconditional L13C patch at 2824019,
CalculateTotalIncomeTaxDeduction at 2859309?2859610; solely reset at
2861061?2861626. Exact amount controls and selectors are already covered
by v3 disabled ownership evidence. No business values were read from DOM.

Read-only latest live aggregate evidence: all three workloads have original
numeric 0/1 selectors and IsIncomeUnder=0, IsIncomeSolely=null. Amendment
and small Normal have absent/null L4/L13C, original amounts 0.0; the
Amendment balance is non-null, so the old coupled v3 gate does not apply.
Large Normal active C2 matches the original L4 stored and all retained
footer TaxBase amounts numerically (lexemes may differ); active C3 has
a nonempty L4 body and matching saved TotalGrossIncome; E16 inactive zero.
No private original amounts or identifiers in this report.

V5 preserves v4 optional rate mapping, v3 exact legacy inactive facts and
all prior contracts. Only source-proven fixed points map. No active E16
without separately reviewed L13C. No recomputation of tax amounts, new
requests or fallback permission. Induk remains PARTIAL. Hosted tests,
review and exact-build live acceptance pending.
