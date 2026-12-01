# Implementation plan

The spec's first-release list, with honest status.

| # | First-release requirement | Status |
|---|---|---|
| 1 | Reliable APK acquisition and validation | **Done** (local .apk / .apks / .xapk / .apkm; CRC, package, version policy, v2/v3 signature, single signer) |
| 2 | Working patch → rebuild pipeline | **Done** for manifest-level patches; tested on fixtures and a real AGP-built APK |
| 3 | Separate application ID `com.mobi.gravity` | **Done** (`package-identity`) |
| 4 | MobiGravity Options | Not started: needs code/resource level (M2) |
| 5 | Material 3 Expressive / Standard switch | Not started: needs M2 + knowledge of the app's UI toolkit |
| 6 | Custom icon | Artwork **done** (`branding/`); applying it to the APK needs M2 |
| 7 | Basic phone compatibility | Partial: orientation unlock; layouts need M3 |
| 8 | Preserve tablet/desktop experience | **Done**: no layout changes are made |
| 9 | Compatibility diagnostics | **Done** (`diagnose`, REPORT.md) |
| 10 | Installation-ready APK output | **Done** at package level (signed, aligned, verified). Not yet installed on a device. |

## Milestones

**M0 — this prototype.** Pipeline, diagnostics, manifest patches, signing, tests, icon art.

**M1 — real-APK baseline.** *Static half done (2 Dec 2026, see RESEARCH.md): architecture,
sign-in, terminal seam and signer known; 2026.11.03 patches cleanly into 27 verified APKs.*
Remaining: a maintainer with a Googlebook (or a Play-installed copy)
runs `inspect`/`diagnose`, installs the M0 output on a phone and tablet, and records: does it
start, how far does setup go, which sign-in path it uses. Pin the signer digest. Answer
the open questions in RESEARCH.md. *Everything after this depends on the answers.*

**M2 — code/resource toolchain.** *Harness done (tools.py, smali.py, codepatch.py);
decode→rebuild→sign round-trip validated in CI against a public APK (see CODE_PATCHING.md).
No behaviour-changing code patch written yet.*
* Toolchain backend: apktool + aapt2 fetched from official releases with pinned hashes;
  smali-level patch API. **done**
* `mobigravity-runtime`: small Android library (Kotlin) built in CI, merged as an extra
  dex + `mobigravity_*` resources.
* Patches: icon (`branding/android/res`), splash theme, MobiGravity Options entry in the
  app's settings, design preference (`Standard` default, `Material 3 Expressive`) stored in
  MobiGravity's own SharedPreferences, applied without reinstalling.
* How the Options entry and theme hook attach depends on M1 findings (Compose vs Views).

**M3 — phone UI.** The main UI is a web UI in a WebView, so: inject a viewport and
responsive CSS on compact widths only; tablet/desktop keep the original layout. Native
Compose screens (setup) get window-size-class changes.

**M4 — terminal.** Patch the identified seam (anchored on the `vm_status` string constant):
the user starts Google's Terminal app; MobiGravity uses its own SSH reachability check
instead of the `MANAGE_TERMINAL`-guarded status query. Ships as a PR, device-tested, never a
push to main. See CODE_PATCHING.md. No permission is worked around.

**Later (spec §9):** desktop-mode polish, keyboard shortcuts, SAF file picker, Sharesheet,
background-task notifications, project import/export, richer diagnostics, an on-device
patcher app.

## Risks

* **Sign-in** looks browser-based (low risk), but is unconfirmed until tested on a device.
* **Server-side integrity enforcement** would have the same effect.
* **apktool rebuild of a large, modern app** can fail on resources; fallback is to keep the
  original resources.arsc and only add an extra resource package, or a binary ARSC editor.
* **Upstream updates** may move seams every release; patches must fail loudly (version
  policy) instead of half-applying.
* **Terms of service.** Google's terms for Antigravity may restrict modification or
  reverse engineering. Contributors and users should read them. This is not legal advice.
