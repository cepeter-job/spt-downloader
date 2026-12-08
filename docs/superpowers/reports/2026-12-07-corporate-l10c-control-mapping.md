# L10-C control mapping review ? issue #385 / PR #419

## Independently reviewed static source

Decoded public JavaScript bytes obtained by ordinary static asset reads with no
business API, browser execution, credentials, cache read, or private data.
Brotli decompression was bounded; decoded full SHA-256 matched the three
provider hashes observed in the accepted main live captures.

| Provider | Decoded bytes | SHA-256 |
| --- | ---: | --- |
| CIT 525.98aaab04bf61e25a.js | 3,356,414 | cf75194244f31615e63b0b4ebe6497a85da088005b8574feb5d743a7ec874239 |
| MAIN main.d61f01fa867aea90.js | 4,489,579 | b9962ab70f213747fb2c1d9da8caa052c4d3cac419355c560a4930475799134d |
| VENDOR vendor.c32c4ee39d966e30.js | 2,525,901 | 6458fddb0ca985860e262293ea1251518f44df497dec987f58ae79eae110d173 |

Decoded character offsets: CIT child constructor/setter around 70,717?73,000;
Question nullish patch at 71,698; getter at 72,191; component template around
74,525?77,828 declares disabled header inputs and string radio values 1/0
with labels Ya/Tidak. Parent binds the child mainFormData to baseFormData
around 2,637,262; baseFormData assigned from original Payload at 2,663,405;
l10cFormData from original current form at 2,667,693. Common callback at
2,711,363 patches the parent's form control rather than replacing the child
input. Visibility owner remains the existing related-transaction predicate.
Current VENDOR radio writeValue excerpt at 2,247,636?2,247,813 has SHA-256
75a3e1ee4d90563e825ffb1e37e07a8f72cfccf8b20c241a6d42976e8c8927f4,
identical to the existing independently reviewed hosted framework fixture.
Do not equate static file inspection to a loaded-provider proof.

## Additive contract

Only the exact reviewed tuple *and* existing positive configured loaded pins,
original selected submitted owner, child history, both bound reference
catalogs, and all prior native gates offer corporate-l10c-controls-v2. V1
checkpoints retain their old source contract and partial fields, including on
the reviewed tuple. Other positively pinned provider combinations keep v1.
The new three-slot profile requires a literal four-digit original numeric
PeriodYear, nonblank safe original string TIN, and an exact tested Question
representation: boolean true/false, numeric lexeme 1/0, string 1/0, or null
(the child explicitly patches string 0). Unknown/unsupported representations
keep all three unresolved, with original evidence retained. No generalized
JavaScript coercion or inferred checkbox state. The independent original-source
contract derives the fields, their types/paths/destinations and the existing
body/ledger/facts without consuming projected fields. Both headers remain
literal Excel strings. The question is a rendered caption plus Ya/Tidak.
Two generated rows above the original table and a question row below its body
after a spacer; no invented TotalTransactionValue footer. The approved
workbook resource is unchanged. No capture, request, reference order,
checkpoint or publication gate is relaxed.

The exact final hosted tests, peer review and positive live acceptance are
still required. A later pin rotation requires separate semantic review
before enabling the new mapping for that combination.
