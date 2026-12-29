# KAP/KJS Coretax reference

Lookup for Kode Akun Pajak (KAP) and Kode Jenis Setoran (KJS) codes seen in MPN
payment data, and how the Merge Sedotan SPT tool maps them. Use it when a payment
lands in `Tidak dialokasikan` or shows a `KAP`/`KJS`/`Jenis Pencatatan`/`Detail`
combination the classifier does not own yet.

- **Official basis:** Peraturan Direktur Jenderal Pajak Nomor **PER-10/PJ/2024**
  (effective 1 January 2025). The current official annex is **PER-8/PJ/2026**,
  which keeps the same KJS `100`/`110` PPh 26 mapping
  (<https://pajak.go.id/berkas/peraturan/XD3LO99lkm/A03RmAblO9#page=10>).
- **Legacy scope:** for tax periods before 2025, PER-10/PJ/2024 Article 11 retains
  **PER-09/PJ/2020** as amended by **PER-22/PJ/2021**; under those legacy rules
  `411127/100` had a different return meaning
  (<https://www.pajak.go.id/sites/default/files/Lampiran%20PER22PJ2021.pdf#page=13>).
  The tool therefore applies the deterministic 100/110 split only to 2025+
  periods and keeps pre-2025 411127 payments unallocated.
- **Compiled reference:** *Kode Akun Pajak & Kode Jenis Setor Era Coretax*,
  penyusun Angga Sukma Dhaniswara, publicly distributed at
  <https://ptpsi.com/wp-content/uploads/2025/02/BOOK-KAP-dan-KJS-Era-Coretax.pdf>
  (retrieved 2026-12-29). The code tables and official Jenis Setoran/Keterangan
  below are the regulatory facts from that book; this page is a condensed
  engineering lookup plus the tool mapping, not a full reproduction of the
  publication. Canonical wording is the regulation and the source PDF.
- This document contains **public tax codes only**. It has no taxpayer NPWP,
  names, amounts, references, or capture output. Examples are synthetic.

Related contract: [Merge Sedotan SPT / MPN reconciliation](contracts/mapping.md).
Classifier: `spt_desktop/sedotan_kkp_mpn.py`.

## Nomor Transaksi structure

Structured portal transaction numbers are ASCII digits only:

```text
KAP(6) + KJS(3) + masa(8) + nomor urut(1-3)
```

The 8-digit masa is the tax period as `MM awal + MM akhir + YYYY`, not a
calendar `DDMMYYYY` date. A single-month masa duplicates the month: `01012025`
is Januari 2025 (`01` awal = `01` akhir); `01032025` is the Januari-Maret range
(`01` awal, `03` akhir). Synthetic example: `4111271100101202580` = KAP
`411127`, KJS `110`, masa `01012025` (Januari 2025), nomor `80`.

The parser full-matches `([0-9]{6})([0-9]{3})([0-9]{8})([0-9]{1,3})` (ASCII
`[0-9]`, so Unicode digits and separators are rejected) and admits the embedded
KJS only when all hold:

- the first six digits equal the row's literal `KAP` (`revenue_code`);
- the embedded masa exactly equals the verified row `period_code`;
- the masa is one valid single month (months 01-12, awal == akhir); a range, an
  impossible month, or a masa/row contradiction fails closed to
  `Tidak dialokasikan`;
- the tax year is 2025 or later (see legacy scope above).

TaxNotice / document references such as `00000/000/00/000/CT/00`
(synthetic format example, not a real notice) contain slashes or letters and
do **not** match this pattern. Those rows keep the
`(KAP, Jenis Pencatatan, Detail)` map (for example `411121` + `TaxNotice` +
`NOTC` → `Tagihan pajak`); they are never KJS-parsed.

## General KJS suffix patterns

KJS meaning is KAP-specific, but the book repeats these families. Confirm the
exact family in the KAP table below or the source PDF before mapping a new code.

| KJS pattern | Family | Notes |
|---|---|---|
| `100`, sometimes `110`/`111` | Masa / periodic SPT setoran | The owning return is in the keterangan: SPT Masa PPh Pasal 21, SPT Masa Unifikasi, SPT Masa PPN, etc. |
| `200`/`201` | Annual return or deposit variant | KAP-specific: `411126/200` = SPT Tahunan PPh Badan; `411611/201` = deposit meterai. |
| `300` | Tagihan / Ketetapan | SPPT/STP/SKP/SK Keberatan/Putusan — assessment/collection, **non-SPT**. |
| `4xx` | Special final / non-standard setoran | e.g. `411128/403` PPh Final Pasal 4(2) sewa tanah/bangunan; `411122/404` PPh 22 ekspor. |
| `500` | Pengungkapan Ketidakbenaran Perbuatan | Pasal 8 ayat (3) UU KUP. |
| `512`/`513` | Tax amnesty / remission | Pengampunan Pajak; Pasal 8 ayat (3) huruf d UU Pengampunan. |
| `520` | Pengungkapan Ketidakbenaran Pengisian SPT | Pasal 8 ayat (4) UU KUP. |
| `521` | Sanksi Kenaikan pengungkapan | Sanksi Kenaikan Pengungkapan Ketidakbenaran Pengisian SPT, Pasal 8 ayat (4). |
| `530` | Penghentian Penyidikan | Pasal 44B UU KUP (pokok dan denda). |
| `800` | Ditanggung Pemerintah (DTP) | Government-borne tax; the `41114x`/`41124x`/`411631` KAPs. |
| `900` / `910` | Pemungut non-Instansi / Instansi Pemerintah | Withholding/collection by a non-government vs government pemungut. |
| `101`–`140` | KAP-specific masa/fasilitas/pemungut variants | PPN/PPnBM/PPh 22, e.g. `411212/101` PPN Impor BKP tak berwujud/JKP luar Daerah Pabean. |

`300`/`500`/`520`/`521` and other non-SPT codes are assessment, disclosure,
sanction, amnesty, DTP, or pemungut flows — not a monthly taxpayer SPT setoran.
The reconciliation keeps them conservative (unallocated or their existing
notice/adjustment provenance) rather than guessing an SPT owner.

## How the tool maps codes today

`_category(row, year)` in `spt_desktop/sedotan_kkp_mpn.py`:

- `TaxReturn` with detail `N`/`A` uses the SPT owner map (`_RETURNS`, plus the
  KJS-aware `411127` resolver).
- Other `(KAP, Jenis Pencatatan, Detail)` combinations use `_OTHER`.
- Cross-year detail, unsupported classifications, non-single monthly periods,
  and unresolved `411127` rows fall to `Tidak dialokasikan`. The overlap guard
  in `resources/sedotan_spt_mpn.xlsx` then blanks the affected PPh 26 summary
  months; annual totals that depend on them stay blank too.

| KAP | Portal key (KJS / Jenis / Detail) | Category written to Q | Owner |
|---|---|---|---|
| `411121` | `100` TaxReturn N/A | `PPh 21` | `_RETURNS` |
| `411124` | `100` TaxReturn N/A | `PPh 23` | `_RETURNS` |
| `411126` | TaxReturn | `PPh Badan setoran` | `_RETURNS` |
| `411126` | `200` Adjustment / `AIP` | `PPh Badan AIP` | `_OTHER` |
| `411127` | `100` TaxReturn N/A | `PPh 26 SPT 21/26` | `_PPH26_KJS_CATEGORY` |
| `411127` | `110` TaxReturn N/A | `PPh 26 Unifikasi` | `_PPH26_KJS_CATEGORY` |
| `411128` | TaxReturn (`403` observed) | `PPh 4(2)` | `_RETURNS` |
| `411211` | TaxReturn | `PPN DN` | `_RETURNS` |
| `411211` | Adjustment / `CF` | `PPN CF` | `_OTHER` |
| `411212` | `101` OtherTaxReturn / `DBP` | `PPN LN` | `_OTHER` |
| `411121` | TaxNotice / `NOTC` (doc reference) | `Tagihan pajak` | `_OTHER` |
| `411618` | `100` Adjustment / `BT` | `Deposit BT` | `_OTHER` |

The category string must exactly match the MPN template block label in column B
(`resources/sedotan_spt_mpn.xlsx`), because the summary `SUMIFS`/`COUNTIFS`
formulas match `$Q$121:$Q$628` against that label. Current PPh 26 labels are
`PPh 26 SPT 21/26` (rows 17–28) and `PPh 26 Unifikasi` (rows 53–64); the
fallback label is `Tidak dialokasikan` (row 107).

### 411127 PPh Pasal 26 split (the KJS-aware case)

PPh Pasal 26 is special: the same KAP can be paid from two different returns.
Per the book p.11:

- **KJS `100`** — *Masa PPh Pasal 26* for PPh 26 terutang yang tercantum dalam
  **SPT Masa PPh Pasal 21** (termasuk SPT pembetulan sebelum pemeriksaan).
  Tool category: `PPh 26 SPT 21/26`.
- **KJS `110`** — *Masa PPh Pasal 26 selain PPh Pasal 21/26*, tercantum dalam
  **SPT Masa Unifikasi** (termasuk SPT pembetulan sebelum pemeriksaan).
  Tool category: `PPh 26 Unifikasi`.
- `300` Tagihan/Ketetapan, `500`/`520`/`521` Pengungkapan/Sanksi are non-SPT and
  have **no** SPT owner in the resolver.

The resolver fails closed: unstructured, non-ASCII or non-fullmatch
`Nomor Transaksi`, embedded-KAP mismatch, an embedded masa that does not exactly
equal the verified row period, an impossible or multi-month masa, pre-2025 tax
periods, unknown/non-SPT KJS, non-TaxReturn rows, cross-year periods, and periods
that are not one exact monthly code all stay `Tidak dialokasikan`. The 100/110
split applies to 2025+ periods (PER-10/PJ/2024; the current PER-8/PJ/2026 annex
confirms the same mapping). Pre-2025 periods remain under PER-09/PJ/2020 as
amended by PER-22/PJ/2021 and keep the fallback, because `411127/100` then had a
different return meaning. Rows already reconciled through MPN detail — the
B-1/DBP/Faktur PPN LN match and the `CF`/`AIP`/`BT`/`NOTC` adjustment and notice
codes — keep their existing provenance and are not re-defaulted by the KJS rule.

### When a code is unmapped

1. Find the row's literal `KAP` (col O), `Jenis Pencatatan` (G), `Detail` (H),
   `Kode Masa` (C), and structured `Nomor Transaksi` (F); read the embedded KJS
   (digits 7–9) when the number is `KAP+KJS+masa+nomor`.
2. Look the KAP/KJS up in the index and detailed tables below, then the source
   PDF / PER-10/PJ/2024 for the official family and owning return.
3. Add the smallest owner change: `_RETURNS` for a static TaxReturn family,
   `_OTHER` for an adjustment/notice/DBP key, or `_PPH26_KJS_CATEGORY` for a
   KJS-split SPT family. Add the matching template block/label if a new
   category is introduced.
4. Add synthetic unit tests in `tests/test_sedotan_mpn.py` using fake structured
   numbers only (for example January-masa fixtures). Never commit a real
   `Nomor Transaksi`, NPWP, amount, UUID, capture, or output value.
5. Update `docs/contracts/mapping.md` when classification, output, or
   verification changes. GitHub Actions is the pytest/packaging/self-test
   evidence; local source/AST or hash checks are not execution evidence.

Known simplification: `411128` TaxReturn is currently booked wholesale to
`PPh 4(2)` (the observed KJS `403` is PPh Final Pasal 4(2) persewaan). The book
lists other `411128` final families (`111` PMSE, `600` Pasal 15 jasa
penerbangan, `107/108/427/428` PPS, `402/416/420/422/432`, etc.). If such a
TaxReturn row appears, confirm the family and consider a KJS-aware split like
`411127` instead of letting it ride the static `PPh 4(2)` owner.

## KAP index (daftar isi)

| KAP | Uraian | Hal. |
|---|---|---|
| `411111` | PPh Minyak Bumi | 5 |
| `411112` | PPh Gas Alam | 5 |
| `411113` | PPh Panas Bumi | 6 |
| `411119` | PPh Migas Lainnya | 6 |
| `411121` | PPh Pasal 21 | 7 |
| `411122` | PPh Pasal 22 | 7 |
| `411123` | PPh Pasal 22 Impor | 8 |
| `411124` | PPh Pasal 23 | 9 |
| `411125` | PPh Pasal 25/29 Orang Pribadi | 9 |
| `411126` | PPh Pasal 25/29 Badan | 10 |
| `411127` | PPh Pasal 26 | 11 |
| `411128` | PPh Final | 11 |
| `411129` | PPh Non Migas Lainnya | 13 |
| `411211` | PPN Dalam Negeri | 14 |
| `411212` | PPN Impor | 16 |
| `411219` | PPN Lainnya | 16 |
| `411221` | PPnBM Dalam Negeri | 17 |
| `411222` | PPnBM Impor | 19 |
| `411229` | PPnBM Lainnya | 19 |
| `411313` | PBB Sektor Perkebunan | 19 |
| `411314` | PBB Sektor Perhutanan | 20 |
| `411315` | PBB Pertambangan Mineral dan Batubara | 20 |
| `411316` | PBB Pertambangan Minyak Bumi dan Gas Bumi | 21 |
| `411317` | PBB Pertambangan Panas Bumi | 22 |
| `411319` | PBB Sektor Lainnya | 22 |
| `411611` | Bea Meterai | 23 |
| `411612` | Penjualan Benda Meterai | 24 |
| `411613` | Pajak Penjualan Batubara | 24 |
| `411618` | Pajak Tidak Langsung Lainnya / Deposit Pajak | 24 |
| `411619` | Pajak Tidak Langsung Lainnya | 25 |
| `411621` | Bunga Penagihan PPh | 25 |
| `411622` | Bunga Penagihan PPN | 26 |
| `411623` | Bunga Penagihan PPnBM | 26 |
| `411624` | Bunga Penagihan PBB | 26 |
| `411629` | Bunga Penagihan Pajak Lainnya | 26 |
| `411141` | PPh Pasal 21 Ditanggung Pemerintah | 27 |
| `411142` | PPh Pasal 22 Ditanggung Pemerintah | 27 |
| `411143` | PPh Pasal 22 Impor Ditanggung Pemerintah | 27 |
| `411144` | PPh Pasal 23 Ditanggung Pemerintah | 27 |
| `411145` | PPh Pasal 25/29 Orang Pribadi DTP | 27 |
| `411146` | PPh Pasal 25/29 Badan DTP | 28 |
| `411147` | PPh Pasal 26 Ditanggung Pemerintah | 28 |
| `411148` | PPh Final Ditanggung Pemerintah | 28 |
| `411149` | PPh Non Migas Lainnya Ditanggung Pemerintah | 28 |
| `411241` | PPN Ditanggung Pemerintah | 28 |
| `411242` | PPnBM DTP Penanganan Pandemi | 29 |
| `411243` | PPnBM Ditanggung Pemerintah | 29 |
| `411631` | Bunga Penagihan PPh Ditanggung Pemerintah | 29 |
| `411641` | Pajak Eksternalitas – Karbon | 29 |
| `411651` | Denda Penagihan PPh | 30 |
| `411652` | Denda Penagihan PPN | 30 |
| `411653` | Denda Penagihan PPnBM | 30 |
| `411654` | Denda Penagihan PBB | 30 |
| `411659` | Denda Penagihan Pajak Lainnya | 31 |

## Detailed KJS for the reconciled taxes

Short Jenis Setoran / owning-return summary for the KAPs that appear in MPN
reconciliation. Assessment (`300`), disclosure (`500`/`520`/`521`), amnesty,
DTP, and pemungut codes are non-SPT unless noted; see the source PDF for full
wording and for KAPs not listed here (Migas, PBB, Bea Meterai, PPnBM, bunga/denda,
karbon).

### 411121 PPh Pasal 21 (p.7)

| KJS | Jenis / sumber |
|---|---|
| `100` | Masa PPh Pasal 21 — SPT Masa PPh Pasal 21 (pembetulan sebelum pemeriksaan). |
| `300` | Tagihan/Ketetapan PPh Pasal 21 (SPPT/STP/SKP/SK/putusan). |
| `500` | Pengungkapan Ketidakbenaran Perbuatan, Pasal 8(3) UU KUP. |
| `520` | Pengungkapan Ketidakbenaran Pengisian SPT, Pasal 8(4) UU KUP. |
| `521` | Sanksi Kenaikan pengungkapan, Pasal 8(4) UU KUP. |

### 411124 PPh Pasal 23 (p.9)

| KJS | Jenis / sumber |
|---|---|
| `100` | Masa PPh Pasal 23 — SPT Masa **Unifikasi**. |
| `300` | Tagihan/Ketetapan PPh Pasal 23. |
| `500` / `520` / `521` | Pengungkapan Perbuatan 8(3), Pengisian SPT 8(4), Sanksi Kenaikan 8(4). |

### 411126 PPh Pasal 25/29 Badan (p.10)

| KJS | Jenis / sumber |
|---|---|
| `100` | Masa PPh Pasal 25 Badan. |
| `200` | Tahunan PPh Badan — SPT Tahunan PPh Badan. Portal adjustment `AIP` is booked as `PPh Badan AIP`. |
| `300` | Tagihan/Ketetapan PPh Badan. |
| `500` / `520` / `521` | Pengungkapan / sanksi, Pasal 8(3)/8(4) UU KUP. |

### 411127 PPh Pasal 26 (p.11)

| KJS | Jenis / sumber | Tool category |
|---|---|---|
| `100` | Masa PPh Pasal 26 — **SPT Masa PPh Pasal 21**. | `PPh 26 SPT 21/26` |
| `110` | Masa PPh Pasal 26 selain PPh Pasal 21/26 — **SPT Masa Unifikasi**. | `PPh 26 Unifikasi` |
| `300` | Tagihan/Ketetapan PPh Pasal 26 (SPPT/STP/SKP/SK/putusan). | unallocated (non-SPT) |
| `500` | Pengungkapan Ketidakbenaran Perbuatan, Pasal 8(3) UU KUP. | unallocated |
| `520` | Pengungkapan Ketidakbenaran Pengisian SPT, Pasal 8(4) UU KUP. | unallocated |
| `521` | Sanksi Kenaikan pengungkapan, Pasal 8(4) UU KUP. | unallocated |

### 411128 PPh Final (p.11–13)

| KJS | Jenis / sumber |
|---|---|
| `100` | Masa PPh Final — SPT Masa Unifikasi. |
| `107` / `108` / `427` / `428` | Program Pengungkapan Sukarela (PPS) / UU HPP variants. |
| `111` | PPh Final PMSE (perdagangan melalui sistem elektronik). |
| `300` | Tagihan/Ketetapan PPh Final. |
| `402` / `432` | PPh Final Pasal 4(2) pengalihan hak atas tanah/bangunan (incl. PPJB). |
| `403` | PPh Final Pasal 4(2) **persewaan** tanah/bangunan — observed portal `TaxReturn`/`N`, booked `PPh 4(2)`. |
| `416` | PPh Final Pasal 19 revaluasi aktiva tetap. |
| `420` | PPh Final Pasal 4(2) usaha dengan peredaran bruto tertentu. |
| `422` | Pengungkapan harta bersih tambahan (SPT Masa PPh Final Pengungkapan Harta Bersih). |
| `500` / `520` / `521` | Pengungkapan / sanksi, Pasal 8(3)/8(4) UU KUP. |
| `600` | PPh Final Pasal 15 jasa penerbangan dalam negeri (SPT Masa Unifikasi). |

### 411211 PPN Dalam Negeri (p.14–15)

| KJS | Jenis / sumber |
|---|---|
| `100` | Setoran Masa PPN Dalam Negeri — SPT Masa PPN DN. Portal adjustment `CF` is booked `PPN CF`. |
| `103` | Kegiatan Membangun Sendiri. |
| `107` / `108` / `109` | KPBPB; tanggung jawab renteng pembeli; penyerahan melalui juru lelang. |
| `111` / `900` / `910` | Pemungutan PPN DN oleh Pihak Lain / pemungut non-Instansi / Instansi Pemerintah. |
| `121` / `122` | PPN semula dapat fasilitas (dapat / tidak dapat dikreditkan). |
| `140` | Pembayaran kembali oleh PNABI. |
| `300` | Tagihan/Ketetapan PPN DN. |
| `500` / `520` / `521` | Pengungkapan / sanksi, Pasal 8(3)/8(4) UU KUP. |

### 411212 PPN Impor (p.16)

| KJS | Jenis / sumber |
|---|---|
| `100` | Setoran Masa PPN Impor BKP. |
| `101` | Setoran Masa PPN Impor BKP tak berwujud / JKP dari luar Daerah Pabean. Portal `OtherTaxReturn`/`DBP` is booked `PPN LN` and reconciled to Faktur B-1. |
| `102` | Setoran Masa atas SP3DRI. |
| `121` / `122` | PPN Impor semula dapat fasilitas (dapat / tidak dapat dikreditkan). |
| `300` | Tagihan/Ketetapan PPN Impor. |
| `900` / `910` | Pemungut PPN Impor non-Instansi / Instansi Pemerintah. |

The book's printed keterangan for `411212/101` cross-references PPh Non Migas /
SPPT wording that appears to be a source typo; the Jenis Setoran label and the
portal `OtherTaxReturn`/`DBP` detail are the reliable identifiers.

### 411618 Deposit Pajak (p.24–25)

| KJS | Jenis / sumber |
|---|---|
| `100` | Setoran untuk Deposit Pajak. Portal adjustment `BT` is booked `Deposit BT`. |
| `200` | Deposit Pajak perpanjangan jangka waktu penyampaian SPT Tahunan. |
| `300` | Tagihan/Ketetapan Deposit Pajak. |
