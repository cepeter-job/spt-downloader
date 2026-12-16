# Pilot combined write RPC ? KKP

## Batasan

PR terpisah setelah #461; default write tetap legacy.
`SPT_KKP_COMBINED_WRITE_RPC=1` hanya untuk worker KKP,
bukan persetujuan operator atau izin endpoint tambahan.
Read default dari #461 tetap berlaku. Tidak ada live write
yang dilakukan dalam pengembangan ini.

## Kontrak

- Allowlist tetap context, create, delete; POST read tetap
  mengikuti mode read yang terpisah.
- Satu RPC dengan original handle, parent route, child URL,
  component binding, dan child document identity. Periksa
  lagi tepat sebelum fetch. Maksimal satu fetch per panggilan.
- Gunakan shared transport, child window primitives, request
  body/header asli, timer dan response handling yang sama.
- Token tidak keluar dari browser. Tidak ada automatic fallback,
  write retry, perubahan consent, atau pengurangan inventory read.
- Refusal binding dengan bukti pre-dispatch dapat mengembalikan
  marker create/delete sebelumnya; RPC hilang atau perubahan
  post-dispatch tidak membuktikan write belum terjadi.
- Context update tidak boleh diulang setelah hasil ambigu;
  existing flow harus memeriksa case/context/inventory sebelum
  create. Marker create/delete bukan marker context.
- Stop tetap diperiksa sebelum/sesudah synchronous RPC; tidak
  menjamin membatalkan write yang telah memasuki RPC.
- Hasil write ambigu tetap memerlukan pemeriksaan Coretax dan
  consent baru. Reconciliation exact dan acknowledged tetap
  wajib sebelum menyatakan baris berhasil.

## Acceptance

Synthetic browser tests: request parity untuk context/create/delete,
HTTP refusal/error/malformed, token, binding refusal sebelum dan
sesudah dispatch, lost RPC, Stop, timeout applied/not applied,
context tidak terlihat, wrong deletion, decline, multi-row success
dan berhenti sebelum baris berikutnya jika hasil tidak pasti.
Default/rollback diuji terpisah. Full CI dan review diperlukan.
Live acceptance harus diotorisasi secara terpisah: fresh preview,
batch kecil create/delete yang memang dikehendaki, exact artifact,
periksa combined_write, jumlah write, outcome dan inventory;
jangan melakukan write tambahan sekadar benchmark.
