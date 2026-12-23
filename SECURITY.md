<a id="pelaporan-keamanan"></a>
# Security reporting

SPT Downloader runs locally and handles potentially confidential data. Do not
put credentials, cookies, browser profiles, NPWP, captures, real
workbooks/PDFs, or private logs in issues, PRs, CI artifacts, or public
comments.

<a id="melaporkan-kerentanan-secara-privat"></a>
## Reporting vulnerabilities privately

Use [Report a vulnerability](https://github.com/cepeter-job/spt-downloader/security/advisories/new)
in the repository's **Security** tab. If the private button/form is not
available for your account, do not replace it with a public issue containing
exploit details. Ask maintainer **@cepeter** to enable private vulnerability
reporting through an existing private channel; enabling GitHub settings is not
done by this repository's code.

The initial report only needs the following five items:

1. Commit or application version, run/attempt, and artifact ID if available.
2. The boundary violated, for example output scope, process ownership, or credential isolation.
3. Reproduction steps with synthetic data and the expected result.
4. Impact and prerequisites actually observed, without sending secrets to prove them.
5. How to reach the reporter back through that private conversation.

Keep original evidence locally according to your institution's policy.
Sanitize copies before sharing, and do not test access beyond authorized
accounts/systems.

<a id="tanggung-jawab-maintainer"></a>
## Maintainer responsibilities

Lead maintainer **@cepeter** reviews private reports, `main` workflow failures,
and Dependabot/CodeQL findings. The triage target is **two business days**;
this is an operational project target, not a 24-hour support service or proof
that notifications have been tested. Record status, owner, fix revision, and
verification evidence in the private report until disclosure coordination is
complete.

<a id="notifikasi-dan-bukti-penerimaan"></a>
### Notifications and receipt evidence

Repository settings and account notification preferences are different
controls. Maintainers check the following receipt paths on the on-duty
account:

1. Choose **Watch → Custom → Security alerts** or **All Activity** on the repository.
2. In [notification settings](https://github.com/settings/notifications), enable
   **Email** and **On GitHub** for **Watching** according to the monitored channels.
3. In the **Actions** section, enable notifications and choose **Only notify for failed
   workflows** if only failures should be sent. Default Actions notifications
   follow the run trigger. For schedules, the recipient follows the workflow
   creator, the last cron modifier, or the person who re-enabled the workflow
   according to change history. These preferences are not proof that all
   `main` failures will be received by the same person.
4. Match one actually received event with the run/report URL and time.
   Record the recipient, receipt time, and backup maintainers who have accepted
   their responsibility. Do not put private report contents or secret addresses in
   public notes, and do not treat enabled settings as proof of delivery.

Official guides: [security notifications](https://docs.github.com/en/subscriptions-and-notifications/how-tos/managing-security-notifications)
and [Actions notifications](https://docs.github.com/en/subscriptions-and-notifications/how-tos/managing-github-actions-notifications).
If there is no backup maintainer or receipt evidence yet, mark both as
unverified; do not list other people without their consent.

When preparing a distribution, maintainers check new advisories, supported
commits, checksum/provenance, and rollback build availability. Do not use old
dependency audit results as a guarantee of current freedom from vulnerabilities.

<a id="versi-dan-lingkup-dukungan"></a>
## Versions and support scope

Fixes target `main` and verified distributions promoted from `main`. PR builds
and historical artifacts are test evidence for specific revisions, not a
separate support channel. See [promotion and rollback](docs/promosi-dan-rollback.md).

Checksums and attestation bind build content/origin; they do not replace
publisher Authenticode. Publishing with a publisher signature requires an
official certificate or signing service provided by the maintainer. Do not
create a self-signed certificate and then call it a trusted publisher identity.

<a id="pemeriksaan-pengaturan-github"></a>
## GitHub settings checks

Before declaring administrative controls active, maintainers check private
vulnerability reporting, secret scanning/push protection, alert access, Actions
permissions, and notifications on the actual account/repository. Absence of an
API field or `403` access does not prove controls are off or on. Save the date
and check results without tokens or private alert payloads.

