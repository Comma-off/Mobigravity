# Building on the phone with Termux

You can run the whole MobiGravity pipeline, including the experimental terminal code patch,
on the device itself in [Termux](https://termux.dev). Nothing leaves your phone.

> The terminal patch is **experimental and untested**. These steps build it; whether the app
> then reaches the VM is what we are trying to find out. The plain `patch` output (no code
> patch) is the one already confirmed to install and launch.

## One-time setup

```sh
pkg update
pkg install python openjdk-17 apktool git python-cryptography
# python-cryptography from pkg avoids a slow Rust build that `pip install cryptography` does
pip install git+https://github.com/Comma-off/Mobigravity
mobigravity --version
```

`apktool --version` and `java -version` should both work before continuing.

## Build

1. Make the installable, renamed APK from your Antigravity copy (this part is already known
   to work):

   ```sh
   mobigravity patch google-antigravity-2026.11.03.xapk -o out --keygen --allow-untested
   ```

   `out/MobiGravity-<version>.apk` is produced and signed with a key created under
   `~/.config/mobigravity/signing` (back it up; updates must use the same key).

2. Apply the experimental terminal code patch to that APK:

   ```sh
   mobigravity codepatch out/MobiGravity-*.apk -o out/MobiGravity-terminal.apk
   ```

   It decodes with apktool, rewrites the two guarded-provider calls (VM status and the
   port-forward toggle), rebuilds, and re-signs with the same key. If the app version differs
   from the one the patch targets, it stops with a clear message instead of guessing.

3. Install `out/MobiGravity-terminal.apk` (tap it, or `pm install`). If you already installed
   an earlier MobiGravity build, uninstall it first (same package, different signing is fine
   since it is all your key, but a clean install avoids confusion).

## Test

1. Open Google's **Terminal** app and start the Linux VM yourself first. MobiGravity never
   acquires the terminal permission; it relies on you starting the VM.
2. Open MobiGravity, go through onboarding to **Setup Android Terminal**.
3. Report what happens. The useful outcomes:
   * it no longer shows the `MANAGE_TERMINAL` permission screen → the status rewrite worked;
   * it now fails later (e.g. "Cannot boot Terminal VM: failed to start SSH proxy", or an SSH
     timeout) → the status step passed and the real question is VM reachability;
   * it proceeds → test the editor/agent.

## Logs

If you have `adb` on a computer, `adb logcat -d > log.txt` right after the failure tells us
far more than a screenshot. In Termux alone you can try `logcat` only on rooted devices.

## If the build fails

* `apktool` decode/build errors: note the message; the app may use a smali feature apktool on
  your Termux version mishandles. Try `pkg upgrade apktool`.
* "cannot locate the VM-status method": the app version differs from the patch target
  (2026.11.03). Open an issue with `mobigravity inspect` output.
