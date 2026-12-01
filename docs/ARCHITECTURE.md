# Architecture

MobiGravity is a **host-side patcher** (Python 3.10+, one runtime dependency:
`cryptography`). It takes the user's own copy of the Antigravity APK and writes a new,
separately installable APK set. It never ships or downloads Google's code.

```
input .apk / .apks / .xapk / .apkm
   │
   ▼
1 acquire      apk.py           read into memory; the input file is never written
2 validate     pipeline.py      package name, version policy, v2/v3 signature, one signer
3 inspect      manifest.py      decode AndroidManifest.xml (axml.py)
               diagnostics.py   compatibility findings (manifest + dex string tables)
4 extract      zipbuild.py      entries → working copies
5 patch        patches/         independent, ordered, documented patches
6 rebuild      zipbuild.py      zipalign-compatible repack (4 B / 16 KiB for .so)
7 sign         signing.py       APK Signature Scheme v2, local MobiGravity key
8 verify       pipeline.py      re-verify signature, alignment, manifest identity
9 output       pipeline.py      base.apk + split_*.apk, REPORT.md, report JSON, INSTALL.md
```

## Modules

| Module | Responsibility |
|---|---|
| `axml.py` | Binary XML parser/writer. Rebuilds the string pool and resource map on write, keeps attributes sorted by resource id. Checked against androguard and a real aapt2-built manifest. |
| `manifest.py` | Read-only `ManifestInfo` summary (package, SDKs, permissions, components…). |
| `apk.py` | Input loading: single APK or split bundle; CRC check; one base, one package, one versionCode. |
| `dex.py` | Reads only the string table of `classes*.dex` for diagnostics. No decompiling. |
| `diagnostics.py` | Findings with severity, evidence and what MobiGravity does about each. |
| `patches/` | `Patch` subclasses. Each gets a `WorkingApk` copy and returns changes + warnings. |
| `zipbuild.py` | Deterministic repack with alignment; drops stale v1 signature files only. |
| `signing.py` | v2 signer, v2/v3 verifier, key generation/storage, optional `apksigner` backend. |
| `pipeline.py` | Orchestration, validation policy, output verification and reports. |
| `cli.py` | `inspect`, `diagnose`, `list-patches`, `keygen`, `verify`, `patch`. |

## Separation of original and MobiGravity code

* Original files are copied byte for byte unless a patch changes them (a test asserts this
  on a real APK).
* MobiGravity's own additions are namespaced: `com.mobi.gravity.*` meta-data today;
  `mobigravity_*` resources and a `com.mobi.gravity.runtime` package later.
* Every output carries `com.mobi.gravity.PATCHES` meta-data listing the patches applied, and
  a JSON report listing every change.

## Adding a patch

1. Subclass `Patch` in `src/mobigravity/patches/`, set `id`, `title`, `description`,
   `default_enabled` / `required` / `base_only`.
2. Register it in `patches/__init__.py` (order matters).
3. Document it in `docs/PATCHES.md` and add tests using `tests/fixtures.py`.

## Two patch levels

**Manifest level (implemented).** Pure Python, no Android SDK needed. Enough for identity,
labels, orientation, library requirements and markers.

**Code and resource level (planned, see IMPLEMENTATION_PLAN.md).** Needed for the
MobiGravity Options screen, design switching, the icon, phone layouts and a terminal
backend. It will add a toolchain backend: apktool (smali + resources) and aapt2, downloaded
on first use from their official releases with pinned SHA-256 hashes, plus a small
MobiGravity runtime library (Kotlin, built by Gradle in CI) merged into the app. Patches
declare which level they need, so the manifest-only path keeps working without Java.

## Signing keys

* Generated locally (`mobigravity keygen` or `patch --keygen`): RSA-3072, self-signed,
  stored in the user config dir (`~/.config/mobigravity/signing`, `%APPDATA%\MobiGravity\signing`,
  or `$MOBIGRAVITY_KEY_DIR`), private key mode 0600.
* Never committed (`.gitignore` blocks `*.pem`, `*.pk8`, `*.jks`, `*.keystore`).
* Updates must use the same key; the key's certificate digest is printed in every report.
