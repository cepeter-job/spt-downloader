# Induk D11 tax-rate option ? issue #385

## Reviewed source

Same exact decoded CIT/MAIN/VENDOR tuple independently verified for the
L10-C and L11-B reviews (see their 2026-12-07 reports). CIT character
positions 2807603?2807900: createTaxRatType calls getSingleReferenceData
for the CIT rate enum, sorts by Code digit and prefixes CodeDescription.
At 2809267 initial setup calls createTaxRatType; 2813015 binds original
MainFormData.TaxRate; the subscriber at 2828555 changes PercentageOfTaxRate
and calls existing calculation logic, not TaxRate. At 2900459 the
dropdown identifies TaxRate and CodeDescription/Code. At 2950900?2951260
its options and original form control are connected. MAIN 3003985 identifies
CIT_TAX_RATE and TX01?TX04; 3053156+ returns ordinary cached Details.
The rate consumer is not the active-version description helper.
Do not emulate arbitrary duplicate/version or cache-mutated options.

## Existing live evidence (read-only)

Amendment has two byte-identical naturally captured singleton snapshots;
large Normal one, small Normal none. The captured catalog contains four
unique TX01?TX04 codes, explicit null ValidFrom/ValidTo and non-prefixed
descriptions. The selected original code in Amendment is TX03; large
Normal TX01. No original packet or taxpayer identity copied to the repo.

## New optional capability

Only the exact reviewed providers, existing v3 structural/submitted
lifecycle, owned rate dropdown structure and capture-owned provider receipt
may offer corporate-induk-submitted-rate-v4. No additional catalogue
request, no cache access, no selected label/value read. Bind all admitted
passive singleton packets, identical full snapshot, same attempt/lifetime/
clock/provider receipt. Restrict to unique reviewed code and safe literal
unprefixed description with explicit null validity. Emit prefix plus
description; the existing worksheet tariff renderer strips the prefix.
Preserve all earlier fields, raw tables, ledger and legacy v1/v2/v3
descriptors. The independent source contract enumerates the field and both
original option paths plus selected code and receipt. Missing, unsupported
or failed reference data leaves the rate unresolved; contradictions remain
fatal under the existing custody policy. No percentage inference,
financial calculation or other Induk slot admission. Induk stays PARTIAL.
Hosted tests, peer review and live workbook acceptance remain pending.
