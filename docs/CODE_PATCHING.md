# Code-level patching (M2)

Manifest patches get the app installed and renamed. Making the **terminal** work on a phone
needs changing the app's compiled code, which means a toolchain the pure-Python path does
not: **apktool** (smali disassemble/reassemble) and **aapt2** (from the Android SDK).

## Status

**Harness only.** The decode → transform → rebuild → sign round-trip exists and is validated
in CI against a public APK (the `codepatch` job). **No behaviour-changing code patch has been
written or tested yet.** The terminal patch below is a design, not shipped code. It will land
on a branch as a pull request and is not considered working until it is built in CI *and*
confirmed on a device.

## Harness

| Module | Role |
|---|---|
| `tools.py` | Finds aapt2 in the SDK; finds apktool on PATH, or downloads a **pinned, SHA-256-verified** release jar into a cache. Refuses an unset/placeholder pin and refuses a hash mismatch. |
| `smali.py` | Pure helpers to locate code in a decoded tree. Anchors on **string constants** (R8 keeps them), never on class/method names (R8 renames them). Refuses to act on an ambiguous or missing anchor. |
| `codepatch.py` | Orchestrates `apktool decode --no-res` → run `CodePatch`es on the project dir → `apktool build`. The result is aligned and signed by the normal pipeline. A patch that makes no change raises (its anchor is gone). |

apktool and aapt2 cannot be fetched inside this project's own sandbox (network allowlist),
so the round-trip is exercised in GitHub Actions, where `tools.py`'s pinned download or a
PATH apktool is available.

## The terminal seam (evidence)

Static analysis of 2026.11.03 with androguard (no decompilation of logic required):

* The app is R8-optimised, so most classes are renamed (e.g. `dcq`, `dcu`). String constants
  survive and are the only stable anchors.
* `content://com.android.virtualization.terminal.provider/vm_status` is a static field
  initialised in the `<clinit>` of one class (obfuscated `dcq`). Reading it is what throws
  on a stock phone:

  > Permission Denial: opening provider …TerminalStatusProvider … requires
  > …permission.MANAGE_TERMINAL

* The terminal **intents** (obfuscated `dcu`) use only ordinary mechanisms: it starts the
  Terminal app with `android-terminal://start?cmd=…` and shares a folder with
  `com.android.virtualization.terminal.action.SHARE_DIRECTORY` / a FileProvider URI.
* SSH is the app's own: `SshBridgeImpl` (kept, it binds `libantigravity_ssh.so`) and a
  vsock→TCP proxy script. Reachability is checked by the app itself (`SSH liveness check`).

There are **three** guarded-provider touches in that manager class, all needing
`MANAGE_TERMINAL`: `getVmStatus` (status read), `setAutoPortForwardEnabled` (port-forward
toggle), and a `registerContentObserver` on the `vm_status` URI (watching for status
changes). The patch neutralises all three. Starting the VM, sharing a folder and connecting
over SSH do not need the permission.

## Design: user-initiated terminal (no permission worked around)

MobiGravity will **not** try to hold, spoof or call around `MANAGE_TERMINAL`. Instead:

1. The user opens Google's **Terminal** app themselves and starts the Linux VM (the app that
   legitimately holds the permission does the privileged part).
2. MobiGravity's patch stops all three guarded-provider accesses: the status read returns
   a faked installed+running status, the port-forward toggle becomes a no-op, and the
   status ContentObserver registration is dropped (the method still pushes that initial
   status to its callback). The app proceeds on its own SSH path without the provider.
3. Everything else (folder share, SSH proxy, language server) stays Google's original code.

This is adaptation to the permissions an ordinary app actually has, by relying on user action
for the privileged part — not circumvention. If a device also blocks the unprivileged SSH/VM
connection, the terminal genuinely cannot work there, and MobiGravity will say so rather than
defeat the check. Chipsets without AVF (some Snapdragon devices) have no Terminal VM at all;
there the terminal is simply unavailable.

The patch is anchored on the `…/vm_status` string constant (located via
`smali.unique_method_for_constant`), so it targets the right method regardless of the
obfuscated class name, and fails loudly if a future build removes or duplicates the anchor.

## Why it is a pull request, not a push to main

It changes runtime behaviour, cannot be unit-tested (only a device shows whether the
unprivileged path reaches the VM), and is obfuscation- and version-specific. It stays on a
branch until built in CI and tested on a device, so `main` never implies a working terminal
that nobody has run.
