# Induk D7/D9 submitted fiscal fixed points ? issue #385

## Current source review

Decoded CIT cf75194244f31615e63b0b4ebe6497a85da088005b8574feb5d743a7ec874239
verified against the accepted provider tuple, as in the prior #385 reports.
At 2812687 and 2812851 the submitted setter patches the original saved
FiscalNetIncomeAfterTax and TaxableIncome. At 2821669 L7 input sets
TotalCarriedForward from its current-year total and recalculates.
At 2827000?2828650 selector callbacks zero inactive investment/vocational
deductions, set carried loss, and subscribe the D7/D9 arithmetic to
original operand changes (D9 uses a one-second debounce). At 2853044
CalculateNetIncomeBeforeTax guards submitted state. At 2854890?2855780
D7 subtracts TotalNetIncomeReduction and TotalGrossIncomeVocational
from NetIncomeBeforeTax; D9 subtracts TotalCarriedForward, truncates
Rupiah toward zero at the thousand boundary, clamps to zero, and also
forces zero for negative fiscal income. At 2861061?2861626 solely mode
can reset deduction controls. Exact worksheet captions appear around
2883400?2884300, and numeric input bindings around 2949713 and 2950429.

Read-only original capture evidence: 3/3 saved D7 and D9 values reconcile
numerically with the above formulas. All three are in the inactive
investment/vocational zero profile; both absent/null-L7 records have
zero carry; large Normal has the reviewed stable-negative L7 owner
and its original current-year total agrees with Induk. All three saved
D9 values are zero. No private amounts, identifiers or packets copied.

## Admission and legacy compatibility

V6 is additive to v5. Require uniquely owned visible disabled decimal
inputs and existing exact reviewed provider/structure/lifecycle gate.
Allow exact bounded integral JSON numbers including negative fiscal income,
no signed zero, guessed null/blank, fractions, non-finite or unsafe amounts.
For D7, require no solely reset, both selectors literal numeric zero,
both absent/null attachment roots with no owner, exact zero deductions,
and the original saved result equals its original operands. D9 depends on
D7 and either inactive absent L7 or stable-negative L7 with the separately
admitted owner, exact original current-year carried loss and history.
No active L13A/B or other L7 profiles admitted. Use the saved values in
the pre-existing worksheet slots; calculation is only a validation.
Preserve v1?v5 descriptors, typed operands, raw table and independent
field/ledger expectations. Missing or contradictory values remain partial.
Hosted CI, review and live acceptance still required.
