# Research notes: Antigravity on Googlebook OS

Status: **mostly desk research.** One APK published under the Antigravity package name has
been inspected (below); it turned out to be a placeholder, not the app. Everything below is from public sources (linked) or from AOSP; anything not
confirmed is marked as such. Update this file when real-APK findings come in.

## What the app is

* Antigravity is Google's agent-first development platform (desktop versions for macOS,
  Windows and Linux; version 2.0 at Google I/O, May 2026). An Android app was published on
  Google Play on 30 Sep 2026 for Googlebook OS, Google's Android-based laptop OS.
  [9to5Google](https://9to5google.com/2026/09/30/google-antigravity-play-store/)
* Package name: `com.google.android.apps.antigravity`; version at launch
  `2026.09.23.988012583`. The app has a native (not web-wrapper) interface.
  [NQ Brief](https://nqbrief.com/en/tech/google-antigravity-play-store-googlebook/)
* Google Play marks ordinary phones incompatible; the listing targets Googlebook OS only.
  [Android Authority](https://www.androidauthority.com/google-antigravity-android-play-store-3717752/)
* Googlebook OS is built on the Android stack with ChromeOS desktop foundations, and runs a
  Linux VM (pKVM). Google describes the Terminal as the "entry point" for agents such as
  Antigravity to use command-line tools inside that VM.
  [Android Developers Blog](https://android-developers.googleblog.com/2026/10/googlebook-linux-terminal-preview-vm.html),
  [9to5Google](https://9to5google.com/2026/10/13/googlebook-linux-app-support/)

## What happens on a phone today

Android Authority sideloaded the APK on a Pixel: it installed and opened, setup screens were
poorly scaled with tiny text, and onboarding stopped at the "Terminal VM" step with a
permission denial involving `TerminalStatusProvider` and `MANAGE_TERMINAL`, even with
Android's Terminal app enabled.
[Android Headlines summary](https://www.androidheadlines.com/2026/10/google-antigravity-hits-play-store-googlebooks.html),
[Gadget Hacks](https://android.gadgethacks.com/news/google-antigravity-app-android-phone-incompatible-why/)

Consequences for MobiGravity:

1. **Installation is not the problem; the terminal integration is.** The app installs on a
   stock Pixel. The first hard failure is a permission check.
2. **`MANAGE_TERMINAL` is unconfirmed in detail.** Its full name, defining package and
   protection level are not public. The evidence fits a permission that Googlebook OS
   grants to Antigravity and a stock phone does not. MobiGravity will not try to obtain or
   spoof it (spec §6: no bypassing security mechanisms).
3. **The phone UI problem is real but separate.** Tiny, unscaled setup screens mean phone
   support needs layout work in the app's UI code, not only manifest changes.

## Android Virtualization Framework (AVF) facts (from AOSP)

* Android's Terminal app is `com.android.virtualization.terminal`. It runs a Debian VM and
  requires `MANAGE_VIRTUAL_MACHINE`, `USE_CUSTOM_VIRTUAL_MACHINE` and the
  `android.software.virtualization_framework` feature.
  [AOSP TerminalApp manifest](https://android.googlesource.com/platform/packages/modules/Virtualization/+/main/android/TerminalApp/AndroidManifest.xml)
* `MANAGE_VIRTUAL_MACHINE` is `signature|privileged|development` (newer revisions use
  `signature|preinstalled|development`); `USE_CUSTOM_VIRTUAL_MACHINE` is
  `signature|development`. A sideloaded app does not get either at install time.
  [AOSP javalib manifest](https://android.googlesource.com/platform/packages/modules/Virtualization/+/b32f6328/javalib/AndroidManifest.xml?autodive=0)

So on stock Android, an ordinary app cannot start or manage the AVF Linux VM itself.

## Identity and signing constraints

* A re-signed APK cannot update or replace Google's install (different signer), which is
  why MobiGravity uses its own application ID `com.mobi.gravity`.
* Renaming the package requires renaming everything that must be unique per device:
  provider authorities and app-defined permissions. Otherwise installing next to the
  original fails with conflicting-provider / duplicate-permission errors.
* Google sign-in for Android apps is registered against a package name plus a
  signing-certificate fingerprint. MobiGravity changes both, so any sign-in that goes
  through that path is expected to fail for the patched app. Whether Antigravity's Android
  app uses that path or browser-based sign-in is **unknown until the real APK is
  inspected** (diagnostics report which libraries are present). MobiGravity will not work
  around authentication.
* Play Integrity verdicts identify re-signed apps by design. If Google's backend enforces
  them for Antigravity, MobiGravity cannot fix that legitimately.

## Prior art

Several unofficial "Antigravity for Android" repositories exist on GitHub. They take
different routes (repackaging the Antigravity CLI inside Termux/PRoot, reusing the
desktop web bundle, or rewrites). Some advertise sign-in "region bypass" builds; MobiGravity
does not follow that path. None was used as a source for this project.

## Inspected: "1.0" from APKMirror (uploaded 24 Oct 2026)

`com.google.android.apps.antigravity`, versionName `1.0`, versionCode 1, 2.7 MB,
sha256 `185ccea8…6ed5bd7`. Valid v1+v2+v3 signature, signer `CN=Android, O=Google Inc.`,
certificate sha256 `618fbe3ba053b7bc58d8b0e9899af7074af6f8a4005b4980d91d8ea842813215`.

* **Not the app.** No activities, no launcher entry, no UI resources. The only component is a
  *disabled* `com.google.android.build.data.PropertiesServiceHolder` service (build metadata).
  The dex files hold only that, the `R` class, and r8/desugared Java library code (`j$.*`).
* minSdk 36 (Android 16), targetSdk 37, compiled against an unreleased SDK ("DEV").
* Its one permission request gives the **full name of the terminal permission**:
  `com.android.virtualization.terminal.permission.MANAGE_TERMINAL`. It is namespaced to
  Android's Terminal app, but neither it nor `TerminalStatusProvider` appears in the public
  AOSP Terminal app manifest, so it is presumably a Googlebook OS addition.
  [AOSP TerminalApp manifest](https://android.googlesource.com/platform/packages/modules/Virtualization/+/main/android/TerminalApp/AndroidManifest.xml)
* The versionName/Code differ from the version reported at Play launch
  (`2026.09.23.988012583`). It may be a pre-launch placeholder listing, or a device-specific
  variant delivered to non-Googlebook devices; which one is unknown.
* MobiGravity's pipeline ran on it end to end (validate → patch → re-sign → verify, also
  confirmed by apksigtool). Diagnostics now flag APKs without activities, and
  `supported_versions.json` marks `1.0` as *broken* (refused) so nobody mistakes it for the app.
* The signer digest is recorded as *observed*, not pinned: it comes from one mirror copy.

## Open questions (need a real APK)

1. UI toolkit (Jetpack Compose? Views?) and where theming is applied. Decides how the
   Material 3 Expressive / Standard switch and the phone layouts can be implemented.
2. How setup talks to the terminal: content provider, bound service, vsock, gRPC?
   Decides whether a replacement terminal backend can plug in at one seam.
3. Sign-in mechanism (Credential Manager / GMS vs browser OAuth).
4. Full manifest: exact `MANAGE_TERMINAL` name, shared libraries, required features,
   native ABIs (Googlebooks may be x86_64 or ARM; a phone needs ARM libraries).
5. Signing certificate digest, to pin in `supported_versions.json`.

Run `mobigravity inspect --manifest` and `mobigravity diagnose --json` on your own copy and
attach the output (never the APK) to an issue.
