# Patches

Run `mobigravity list-patches -v` for the same list from the code. Patches run in this order.

## `package-identity` (required)

**What:** changes the manifest `package` from `com.google.android.apps.antigravity` to
`com.mobi.gravity`.

**Also renames**, because each must be unique on a device:

* provider `android:authorities` that start with the original package;
* permissions the app itself declares with the original prefix, and every reference to them
  (`uses-permission`, component `android:permission`, `readPermission`, `writePermission`);
* fully qualified `android:process` and `android:taskAffinity` values.

**Expands first:** relative class names (`.MainActivity`, `MainActivity`) in application and
component attributes are made absolute, since the platform resolves them against the
manifest package. Java/Kotlin classes keep their original names; the code is not touched.

**Authority policy.** Authorities that the app's code hard-codes (in 2026.11.03:
`…fileprovider`, used to hand the setup script to the Terminal app, and `…documents`) are
**kept by default**, because renaming them in the manifest alone breaks the code that uses
them. The cost: the result cannot be installed on a device that also has the original app
(only Googlebooks, where MobiGravity is not needed). `--rename-all-authorities` renames them
anyway. `<queries>` entries name other apps' providers and are never touched.

**Warnings it produces:**

* an authority that does not start with the package is left as is (it would conflict if the
  original app is also installed);
* an authority that also appears as a literal string in the app's dex code: code that builds
  `content://` URIs from that literal will not reach the renamed provider. Fixing that
  needs the planned code-level patches.

## `app-label` (default)

Sets the launcher name to **MobiGravity** on `<application>` and on launcher activities that
set their own label, so the patched app is never shown as Google's original.

## `unlock-orientation` (default)

Removes `android:screenOrientation` only where an activity is locked to a landscape value
(`landscape`, `sensorLandscape`, `reverseLandscape`, `userLandscape`). Portrait locks and
unlocked activities are untouched. No-op if nothing is landscape-locked. Tablet and desktop
behaviour is unchanged: those devices are landscape anyway.

## `optional-shared-libraries` (opt-in)

Sets `android:required="false"` on `<uses-library>` / `<uses-native-library>`. The package
manager otherwise refuses installation when a required library is missing. Risk: if the
app's code then calls into the missing library without checking, it crashes at that point.
Use only when diagnostics show a library is the install blocker.

## `mobigravity-marker` (required)

Adds `com.mobi.gravity.PATCHER_VERSION`, `com.mobi.gravity.ORIGINAL_PACKAGE` and
`com.mobi.gravity.PATCHES` meta-data to `<application>`, marking the build as modified and
recording what was applied.

## Not patches, but always done by the pipeline

* Old v1 (JAR) signature files in `META-INF/` and the Play source-stamp file
  (`stamp-cert-sha256`) are removed (they would be invalid); `package-identity` also drops
  the `com.android.stamp.*` meta-data. Other `META-INF` files (service loaders, Kotlin
  metadata) are kept.
* Split sets are merged into **one universal APK** by default (`--keep-splits` to opt out):
  files from the ABI/density/language splits are added to the base, their
  `resources.arsc` tables are merged into the base table (key and string indices remapped;
  every original entry is re-checked in the result), and the `requiredSplitTypes` /
  `splitTypes` attributes and Play split meta-data are removed. Feature splits or splits
  containing code are refused.
* Entries are realigned and the APK is signed with the MobiGravity key.
