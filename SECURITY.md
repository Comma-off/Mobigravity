# Security policy

## Reporting a vulnerability

Please report security issues privately through GitHub's "Report a vulnerability"
(Security Advisories) on this repository, not in public issues. Include steps to reproduce
and the MobiGravity version. We aim to acknowledge within 7 days.

In scope: the patcher (e.g. malicious input APKs causing path traversal, code execution or
resource exhaustion), signing-key handling, and anything MobiGravity adds to patched apps.

Out of scope: vulnerabilities in Google's Antigravity itself; report those to Google.

## Design notes

* Inputs are untrusted. MobiGravity reads ZIPs in memory, never extracts entries to disk by
  their stored names, and caps input size at 2 GiB.
* The input APK's signature is verified before patching; a tampered or unsigned input is
  refused. Once a genuine signer digest is pinned in `supported_versions.json`, other
  signers are refused too.
* Your signing key is created locally with file mode 0600 and never leaves your machine.
  Anyone with it can publish updates your devices will accept: back it up and protect it.
* Patched apps are signed by you, not Google. Treat them as software you built.
