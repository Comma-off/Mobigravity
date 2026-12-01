# Supported Antigravity versions

The source of truth is `src/mobigravity/data/supported_versions.json`.

| versionName | Status | Notes |
|---|---|---|
| 2026.09.23.988012583 | untested | Version on Google Play at launch (press reports). |
| 1.0 (code 1) | broken | Placeholder with no app code or UI (APKMirror, 24 Oct 2026). See RESEARCH.md. |

* **supported**: tested end to end with this MobiGravity release; patches without flags.
* **untested** or not listed: refused unless you pass `--allow-untested`.
* **broken**: always refused.

To promote a version, attach to a pull request: the `inspect` and `diagnose --json` output,
the input signing-certificate digest (printed during `patch`), the device(s) and Android
versions tested, and which features worked. Never attach the APK.

`observed_signer_cert_sha256` records digests seen on inputs that are not yet confirmed.
`known_signer_cert_sha256` is empty until a maintainer records the digest from a genuine
copy. Once filled in, inputs signed by any other certificate are refused.
