<a id="rilis-bertahap-ppn-masa-melalui-dom"></a>
# Phased release: PPN Masa through DOM

This release prioritizes PPN Masa. Use **Pengaturan → Sumber detail → DOM** (or `--detail-source dom` on the CLI). Native PPN JSON and Unifikasi/PPh 21-specific fixes are handled separately; this release does not claim native JSON Masa support.

<a id="perubahan-ppn"></a>
## PPN changes

- Attachment names A-1/A-2/B-1/B-2/B-3 are bound to the matching templates without changing the source form names.
- Induk values are bound by visible label, group, and column position; blank columns do not shift subsequent values.
- Recognized attachment columns are mapped; extra columns and footers without a slot yet are retained as source evidence below the form.
- Ringkasan/Audit reports PPN template mapping separately from capture completeness. Unmapped values are not silently treated as missing or complete.
- `resume.xlsx` indexes selected results and old workbooks in folders that passed scope verification. SPT/PDF replacement still requires consent; decline preserves the old results.

<a id="batas-verifikasi"></a>
## Verification limits

CI must pass on the release commit for the full suite, not only PPN tests. Real acceptance covers January and February PPN containing data within the authorized scope, with original file hashes unchanged. A publication cancelled because replacement was not approved must be distinguished from a completed capture/export.

Download the ZIP from a successful `main` build and match the checksum. Extract the full ZIP, run `SPTDownloader.exe`, select **DOM**, then select only the required PPN SPT. CAPTCHA/MFA remain completed manually.

