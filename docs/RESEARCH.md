# Research notes: Antigravity on Googlebook OS

Status: the real app (**2026.11.03.1014295909**) has been inspected statically with
MobiGravity's own tools (manifest, file list, dex string tables; no decompilation). It has
not yet been run on a device. An earlier "1.0" package turned out to be a placeholder. Everything below is from public sources (linked) or from AOSP; anything not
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

## Inspected: 2026.11.03.1014295909 (Uptodown XAPK, 2 Dec 2026)

27 APKs: base (35 MB), `config.arm64_v8a` (58 MB), `config.mdpi`, 24 language splits.
versionCode 2370, minSdk 36 (Android 16), targetSdk 37. Same Google signing certificate as
the 1.0 placeholder (now pinned). Base requires ABI and density splits.

**How the app is built (from manifest, file list and code strings):**

* **Backend runs on Android itself.** `lib/arm64-v8a/liblanguage_server.so` (173 MB, the
  same language server as desktop Antigravity, reporting IDE version 2.29.0) is started by
  `LanguageServerService`, a special-use foreground service. Only arm64 is shipped, which
  suits phones.
* **The UI is the desktop web UI in a WebView.** A Compose shell (`LanguageServerScreen`)
  hosts a WebView loading the language server's UI from `https://127.0.0.1:<port>`, with a
  small `window.electronNative` shim injected. So the *desktop* interface is what phones
  get today; phone layout work is mostly CSS/viewport work on that web UI.
* **Sign-in is browser OAuth.** `OAuthActivity` plus an `antigravity://oauth-success` /
  `auth-success` deep link and a Custom Tabs query. That flow is not tied to the package
  name or signing key. Play-services sign-in classes are present (library code), but the
  primary flow looks browser-based. **This removes the biggest risk** (to be confirmed on a
  device).
* **Terminal = SSH into the Android Terminal VM.** The app does not own a VM. It:
  1. starts the Terminal app (`com.android.virtualization.terminal`) by intent;
  2. hands it a setup script via its FileProvider (installs `openssh-server`, adds an
     app-generated key to `/home/droid/.ssh/authorized_keys`, runs sshd on port 2222);
  3. starts a small Python vsock→TCP forwarder in the VM, connects to the VM over **vsock**
     using a guest CID, and exposes that to the language server as an SSH proxy on the
     abstract socket `zerog_vm_ssh_proxy`;
  4. reads VM state from `content://com.android.virtualization.terminal.provider/vm_status`
     and toggles the Terminal app's auto port forwarding (`setAutoPortForwardEnabled`);
  5. shares folders with `com.android.virtualization.terminal.action.SHARE_DIRECTORY`.
  `libantigravity_ssh.so` is the SSH client; `assets/aarch64/bin/language_server_shim`
  (104 MB) is deployed into the VM.
* **Privileged pieces on a stock phone:** step 4 (the provider is guarded by
  `MANAGE_TERMINAL`; confirmed on a device, see below) and probably the direct vsock connection
  from an ordinary app (SELinux; unverified). Everything else (starting the Terminal app,
  the setup script, SSH itself) uses ordinary mechanisms.
* `uses-feature com.google.desktop.gms` (required) does not appear in the code: likely
  only a Play Store filter, irrelevant for sideloading.
* Provider authorities `…fileprovider` and `…documents` are hard-coded in the code, so the
  identity patch keeps them by default (see PATCHES.md).
* Bundled agent skills (`assets/skills/…`) and an `AGENTS.md` describe the Android-host /
  Linux-VM split for the agent.

## Second device test (2 Dec 2026): status checks cleared, VM-management wall

With the `terminal-user-vm` code patch (all three guarded-provider reads neutralised:
getVmStatus, setAutoPortForwardEnabled, and the vm_status ContentObserver), setup moved
**past** the status screen to the next step and failed differently:

> Permission Denial: starting Intent { act=…VIEW dat=android-terminal://start/… 
> pkg=com.android.virtualization.terminal cmp=…/.new2.ui.TerminalIntentActivity … }
> from … com.mobi.gravity … requires …permission.MANAGE_TERMINAL

So reading status and *managing* the VM are both gated, at different points. The app boots
and provisions the VM by firing `android-terminal://start?cmd=<setup script>` at the Terminal
app's `TerminalIntentActivity`, which itself requires MANAGE_TERMINAL. That is the genuine
privileged operation (start the VM, install sshd, authorise the app's key).

**Boundary reached.** Our design has the *user* do the privileged VM management. The next
step (not yet built) is to patch the app to stop auto-starting/provisioning the VM and
instead surface its SSH public key + the setup commands, so the user runs them once in a VM
they started themselves; the app is then only an SSH client. Open question after that: whether
an ordinary (non-MANAGE_TERMINAL) app can reach the VM's sshd over vsock at all. This is where
testing paused.

## First device test (2 Dec 2026, user's phone)

The universal MobiGravity APK built from 2026.11.03 **installed and launched**, showing
Google's onboarding (Notifications / Setup Android Terminal / Create an app directory /
Start Antigravity Service) at desktop scale. "Setup Android Terminal" fails with:

> Permission Denial: opening provider com.android.virtualization.terminal.TerminalStatusProvider
> from ProcessRecord{… com.mobi.gravity …} requires
> com.android.virtualization.terminal.permission.MANAGE_TERMINAL or …MANAGE_TERMINAL

So this phone's Terminal app *does* ship `TerminalStatusProvider` (newer than public AOSP
`main`), guarding it with MANAGE_TERMINAL for both read and write. The failure is exactly
step 4 of the terminal flow above (the `vm_status` query), as predicted. A Shizuku/ADB `pm grant` of the permission to the
renamed app was refused on the device (2 Dec 2026), consistent with **signature-level**
protection (no `development` flag): shell cannot grant it, so no sideloaded or re-signed app
can hold it. The user-initiated code patch is therefore the only legitimate route.

## Open questions (need a device)

1. ~~UI toolkit~~ — Compose shell + WebView web UI (answered statically).
2. ~~Terminal seam~~ — SSH over vsock to the Terminal VM; privileged parts identified.
3. ~~Sign-in~~ — browser OAuth, statically; confirm it completes on a phone.
4. ~~Manifest, ABIs~~ — answered; arm64 only.
5. ~~Signer digest~~ — pinned.
6. **New:** on a Pixel with Android 16 and the Terminal app, how far does the patched app
   get? Does the language server start and the web UI load? Does sign-in finish?
7. **New:** can an ordinary app open a vsock connection to the Terminal VM on stock
   Android, or must the SSH hop go over the Terminal app's TCP port forwarding instead?

Run `mobigravity inspect --manifest` and `mobigravity diagnose --json` on your own copy and
attach the output (never the APK) to an issue.
