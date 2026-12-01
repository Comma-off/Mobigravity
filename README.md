<p align="center"><img src="branding/png/preview-squircle-192.png" width="96" alt="MobiGravity icon"></p>

# MobiGravity

An open-source patcher that adapts Google's **Antigravity** app for Googlebook OS
(`com.google.android.apps.antigravity`) to ordinary Android phones, tablets and desktop-mode
devices. It installs the result as a separate app, **`com.mobi.gravity`**, keeps as much of
the original app as possible, and reports clearly what cannot work outside Googlebook OS.

> **Status: early prototype (0.1.0.dev0).** The patch pipeline works end to end, is tested
> on synthetic fixtures and a real AGP-built APK, and patches Antigravity 2026.11.03 into 27
> verified APKs. The output has **not yet been installed on a device.** The UI features (MobiGravity Options, design
> switch, icon in the APK, phone layouts) and a terminal backend are planned, not built.
> See [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md).

MobiGravity does not include or download any Google code. You patch your own copy.
MobiGravity does not bypass sign-in, licensing, integrity checks or permissions. It is not
affiliated with or endorsed by Google.

## Why a patcher is needed

The Play listing is limited to Googlebook OS. Sideloaded onto a Pixel, the app installs, but
the UI is not scaled for phones and setup stops with a `MANAGE_TERMINAL` permission denial:
the app expects Googlebook's privileged Linux-VM integration
([details and sources](docs/RESEARCH.md)).

## What it does today

```
mobigravity patch antigravity.apks -o out/ --keygen --allow-untested
```

1. Loads a single APK or a split set (`.apk`, `.apks`, `.xapk`, `.apkm`, `.zip`). The
   input is only read, never written.
2. Validates package name, version policy and the v2/v3 signature of every APK.
3. Runs **compatibility diagnostics** (permissions, features, libraries, splits, ABIs,
   sign-in and integrity libraries, terminal/AVF references).
4. Applies patches: [separate app ID, MobiGravity label, landscape unlock, build marker,
   optional library relaxing](docs/PATCHES.md).
5. Merges split sets into **one universal APK** (resources tables merged and re-checked),
   rebuilds with zipalign-compatible alignment, signs with **your local MobiGravity key**
   (APK Signature Scheme v2), verifies the result, and writes
   `MobiGravity-<version>.apk`, `REPORT.md`, `mobigravity-report.json` and `INSTALL.md`.

Other commands: `inspect [--manifest]`, `diagnose [--json]`, `list-patches -v`, `keygen`,
`verify`, and `codepatch` (experimental code-level patches; needs apktool + Java — see
[docs/TERMUX.md](docs/TERMUX.md) to build on the phone).

## Install and run

```bash
git clone https://github.com/Comma-off/Mobigravity && cd Mobigravity
python3 -m venv .venv && . .venv/bin/activate
pip install -e .
mobigravity --help
```

Requirements: Python 3.10+. No Android SDK or Java needed. If Android build-tools are
installed (`ANDROID_HOME`), `apksigner verify` also runs on the output, and
`--signer apksigner` can sign with it instead.

### Getting your Antigravity APK

Use a copy you obtained legitimately, for example pulled from your own Googlebook with
`adb shell pm path com.google.android.apps.antigravity` and `adb pull` (pull **every** path
listed: Play installs split APKs). Do not share the APK in issues.

### Installing the output

Open `MobiGravity-<version>.apk` on the device, or `adb install out/MobiGravity-*.apk`.
With `--keep-splits` you get the split set instead: `adb install-multiple out/*.apk`.

Keep your signing key (printed path) backed up: updates must use the same key.

## Documentation

* [Research notes and sources](docs/RESEARCH.md)
* [Architecture](docs/ARCHITECTURE.md) · [Patches](docs/PATCHES.md)
* [Compatibility and terminal options](docs/COMPATIBILITY.md)
* [Supported versions](docs/SUPPORTED_VERSIONS.md) · [Plan and status](docs/IMPLEMENTATION_PLAN.md)
* [Code-level patching & the terminal seam](docs/CODE_PATCHING.md) · [Building on the phone (Termux)](docs/TERMUX.md)
* [Branding](docs/BRANDING.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

## Development

```bash
pip install -e '.[test]'
pytest
# optional: run the real-APK tests with any aapt2-built APK, e.g. Appium Settings (Apache-2.0)
npm pack io.appium.settings && tar xzf io.appium.settings-*.tgz
MOBIGRAVITY_REAL_APK=package/apks/settings_apk-debug.apk pytest
```

## Legal

MobiGravity is free software under the **GNU Lesser General Public License v3.0 or later**
([COPYING.LESSER](COPYING.LESSER), which builds on the GPL v3 in [COPYING](COPYING)). It
contains only original code and artwork.
"Google", "Antigravity" and "Googlebook" are trademarks of Google LLC, used here only to
describe compatibility. Google's terms of service for Antigravity may restrict modifying
the app; read them before use. Nothing here is legal advice.
