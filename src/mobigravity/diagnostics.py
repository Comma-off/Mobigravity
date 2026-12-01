# SPDX-License-Identifier: LGPL-3.0-or-later
"""Compatibility diagnostics: what in this APK is likely to work, or not, on standard Android.

Every finding states where it comes from (the manifest, the code's string table, or the
APK's file list) and what MobiGravity does about it. Findings are evidence for a person to
read; they are not proof that a feature works or fails at runtime.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass, field

from . import dex
from .apk import InputPackage

BLOCKER, WARNING, INFO = "blocker", "warning", "info"

# What MobiGravity does about a finding.
ST_PATCHED = "handled by default patch"
ST_PATCH_AVAILABLE = "opt-in patch available"
ST_PLANNED = "planned (not in this release)"
ST_NOT_REPRODUCIBLE = "cannot be reproduced on stock Android"
ST_INVESTIGATE = "needs investigation on a real device"
ST_NONE = "no action needed"


@dataclass
class Finding:
    id: str
    severity: str
    area: str
    title: str
    detail: str
    status: str
    evidence: list[str] = field(default_factory=list)


# Permissions known to be granted to ordinary sideloaded apps on stock Android (install-time
# "normal" permissions, runtime "dangerous" ones, and special app-op permissions the user can
# grant in Settings). Anything not listed is reported as unverified rather than guessed.
_GRANTABLE = {
    "INTERNET", "ACCESS_NETWORK_STATE", "ACCESS_WIFI_STATE", "CHANGE_NETWORK_STATE",
    "CHANGE_WIFI_STATE", "WAKE_LOCK", "VIBRATE", "RECEIVE_BOOT_COMPLETED", "FOREGROUND_SERVICE",
    "FOREGROUND_SERVICE_DATA_SYNC", "FOREGROUND_SERVICE_SPECIAL_USE",
    "FOREGROUND_SERVICE_CONNECTED_DEVICE", "FOREGROUND_SERVICE_MEDIA_PLAYBACK",
    "FOREGROUND_SERVICE_MICROPHONE", "FOREGROUND_SERVICE_CAMERA", "POST_NOTIFICATIONS",
    "QUERY_ALL_PACKAGES", "REQUEST_INSTALL_PACKAGES", "REQUEST_DELETE_PACKAGES",
    "USE_BIOMETRIC", "USE_FINGERPRINT", "CAMERA", "RECORD_AUDIO", "READ_EXTERNAL_STORAGE",
    "WRITE_EXTERNAL_STORAGE", "READ_MEDIA_IMAGES", "READ_MEDIA_VIDEO", "READ_MEDIA_AUDIO",
    "READ_MEDIA_VISUAL_USER_SELECTED", "MANAGE_EXTERNAL_STORAGE", "SYSTEM_ALERT_WINDOW",
    "SCHEDULE_EXACT_ALARM", "USE_EXACT_ALARM", "ACCESS_FINE_LOCATION", "ACCESS_COARSE_LOCATION",
    "BLUETOOTH", "BLUETOOTH_ADMIN", "BLUETOOTH_CONNECT", "BLUETOOTH_SCAN", "NFC",
    "READ_CONTACTS", "GET_ACCOUNTS", "MODIFY_AUDIO_SETTINGS", "REQUEST_IGNORE_BATTERY_OPTIMIZATIONS",
    "USE_FULL_SCREEN_INTENT", "READ_PHONE_STATE", "ACCESS_NOTIFICATION_POLICY",
    "RUN_USER_INITIATED_JOBS", "HIGH_SAMPLING_RATE_SENSORS", "NEARBY_WIFI_DEVICES",
}

# Platform permissions that third-party (non-system, non-platform-signed) apps cannot hold
# on stock builds. Sources are cited in docs/RESEARCH.md.
_RESTRICTED = {
    "android.permission.MANAGE_VIRTUAL_MACHINE":
        "AOSP declares it signature|privileged|development (newer revisions: "
        "signature|preinstalled|development), so a sideloaded app does not get it at install. "
        "The development flag means `adb shell pm grant` may work on some builds; untested.",
    "android.permission.USE_CUSTOM_VIRTUAL_MACHINE":
        "AOSP declares it signature|development, so a sideloaded app does not get it at install. "
        "The development flag means `adb shell pm grant` may work on some builds; untested.",
}

# Code-level markers searched for in the dex string tables.
_AUTH_MARKERS = {
    "com.google.android.gms.auth.api.signin": "legacy Google Sign-In (Play services)",
    "com.google.android.gms.auth.api.identity": "Google Identity Services (Play services)",
    "com.google.android.libraries.identity.googleid": "Sign in with Google via Credential Manager",
    "androidx.credentials": "AndroidX Credential Manager",
}
_INTEGRITY_MARKERS = {
    "com.google.android.play.core.integrity": "Play Integrity API",
    "com.google.android.gms.safetynet": "SafetyNet Attestation (deprecated)",
}
_TERMINAL_MARKERS = ("com.android.virtualization.terminal", "TerminalStatusProvider",
                     "MANAGE_TERMINAL", "android.system.virtualmachine")

_API_NAMES = {24: "7.0", 25: "7.1", 26: "8.0", 27: "8.1", 28: "9", 29: "10", 30: "11", 31: "12",
              32: "12L", 33: "13", 34: "14", 35: "15", 36: "16"}


def _api(n: int | None) -> str:
    if n is None:
        return "unknown"
    return f"API {n} (Android {_API_NAMES[n]})" if n in _API_NAMES else f"API {n}"


def run(pkg: InputPackage) -> list[Finding]:
    f: list[Finding] = []
    base = pkg.base
    info = base.info
    bz = base.zip()
    table = dex.StringTable(bz)
    all_strings = table.all()

    # ---- package & SDK -----------------------------------------------------
    f.append(Finding("sdk", INFO, "platform", "SDK levels",
                     f"minSdkVersion {_api(info.min_sdk)}, targetSdkVersion {_api(info.target_sdk)}. "
                     "Phones and tablets older than the minimum cannot install the app.",
                     ST_NONE))
    if info.min_sdk is not None and info.min_sdk < 24:
        f.append(Finding("sdk-v1-signing", WARNING, "signing", "Needs v1 (JAR) signing",
                         "minSdkVersion is below 24, so a v2-only signature would not install on "
                         "the oldest supported devices. Use --signer apksigner.", ST_NONE))
    if info.shared_user_id:
        f.append(Finding("shared-uid", BLOCKER, "identity", "android:sharedUserId is set",
                         f"sharedUserId={info.shared_user_id}. A re-signed app cannot join a shared "
                         "UID owned by another signer.", ST_NOT_REPRODUCIBLE))

    # ---- is there an app here at all? ---------------------------------------
    activities = [c for c in info.components if c.tag in ("activity", "activity-alias")]
    if not activities:
        f.append(Finding(
            "no-ui", BLOCKER, "packaging", "No activities: this APK has no user interface",
            f"The manifest declares {len(info.components)} component(s) and no activity, so "
            "there is nothing to launch. This looks like a placeholder or support package, "
            "not the Antigravity app itself. Patching it is possible but produces nothing usable.",
            ST_NONE, [f"manifest: {', '.join(c.tag + ' ' + c.name for c in info.components) or 'no components'}"]))
    elif not any(c.is_launcher for c in activities):
        f.append(Finding("no-launcher", WARNING, "packaging", "No launcher activity",
                         "Nothing appears in the app drawer; the app can only be started by "
                         "other apps or the system.", ST_INVESTIGATE))

    # ---- permissions --------------------------------------------------------
    declared = set(info.declared_permissions)
    for perm in info.uses_permissions:
        short = perm.rsplit(".", 1)[-1]
        if perm in declared:
            continue
        if "MANAGE_TERMINAL" in perm:
            f.append(Finding(
                "perm-manage-terminal", BLOCKER, "terminal", f"Requires {perm}",
                "Press testing of this app on a Pixel (Android Authority, Oct 2026) reported a "
                "permission denial from TerminalStatusProvider for MANAGE_TERMINAL during "
                "'Terminal VM' setup, even with Android's Terminal app enabled. Neither the "
                "permission nor TerminalStatusProvider is in the public AOSP Terminal app "
                "manifest, so it appears to be a Googlebook OS addition that a stock phone lacks. "
                "MobiGravity will not try to obtain it; terminal features need an independent "
                "backend.", ST_PLANNED, [f"manifest uses-permission {perm}"]))
        elif perm in _RESTRICTED:
            f.append(Finding(f"perm-{short.lower()}", BLOCKER, "terminal",
                             f"Requires restricted permission {perm}", _RESTRICTED[perm],
                             ST_INVESTIGATE, [f"manifest uses-permission {perm}"]))
        elif perm.startswith("android.permission."):
            if short not in _GRANTABLE:
                f.append(Finding(f"perm-{short.lower()}", WARNING, "permissions",
                                 f"Unverified platform permission {perm}",
                                 "Not on MobiGravity's list of permissions known to be grantable to "
                                 "sideloaded apps. Check on a device with "
                                 f"`adb shell dumpsys package permission {perm}`.",
                                 ST_INVESTIGATE, [f"manifest uses-permission {perm}"]))
        else:
            f.append(Finding(f"perm-{short.lower()}", WARNING, "permissions",
                             f"Permission defined by another package: {perm}",
                             "Granted only if the defining package (often a Googlebook system "
                             "component or Google Play services) is installed and allows it.",
                             ST_INVESTIGATE, [f"manifest uses-permission {perm}"]))

    # ---- features & libraries ----------------------------------------------
    for name, required in info.uses_features:
        if not required:
            continue
        sev, status = INFO, ST_NONE
        detail = ("Declared as required. Google Play uses this to hide the app from devices "
                  "without the feature; sideloaded installs ignore it, but code may still check "
                  "for it.")
        if name in ("android.hardware.type.pc", "android.software.virtualization_framework") \
                or not name.startswith("android."):
            sev, status = WARNING, ST_INVESTIGATE
        ev = [f"manifest uses-feature {name}"]
        if name in all_strings:
            ev.append("the feature name also appears in the app's code (it may check for it)")
        else:
            detail += " The name does not appear in the app's code, so it is probably only a Play filter."
            if sev == WARNING:
                sev, status = INFO, ST_NONE
        f.append(Finding(f"feature-{name}", sev, "features", f"Requires feature {name}", detail,
                         status, ev))
    for tag, libs in (("uses-library", info.uses_libraries),
                      ("uses-native-library", info.uses_native_libraries)):
        for name, required in libs:
            if required:
                f.append(Finding(
                    f"lib-{name}", BLOCKER, "libraries", f"Requires shared library {name}",
                    "The package manager refuses to install an app whose required library is "
                    "missing from the device. Stock phones may not ship it.",
                    ST_PATCH_AVAILABLE + " (optional-shared-libraries)", [f"manifest {tag} {name}"]))

    # ---- components ---------------------------------------------------------
    for c in info.components:
        for a in c.authorities:
            if not (a == info.package or a.startswith(info.package + ".")):
                f.append(Finding(
                    f"authority-{a}", WARNING, "identity", f"Provider authority outside the package: {a}",
                    "package-identity leaves it unchanged, so the patched app and the original "
                    "cannot be installed on the same device at the same time.", ST_INVESTIGATE,
                    [f"manifest provider {c.name}"]))
        if c.tag == "activity" and c.screen_orientation in (0, 6, 8, 11):
            f.append(Finding(f"orientation-{c.name}", WARNING, "phone-ui",
                             f"Landscape-locked activity {c.name}",
                             "Unusable on a phone held upright.", ST_PATCHED + " (unlock-orientation)"))

    # ---- splits -------------------------------------------------------------
    root = base.manifest_doc.root
    needs_splits = bool(root.get("isSplitRequired")) or root.get("requiredSplitTypes") is not None \
        or bool(info.meta_data.get("com.android.vending.splits.required"))
    if needs_splits and not pkg.splits:
        f.append(Finding("missing-splits", BLOCKER, "packaging", "Base APK without its splits",
                         "This base APK expects configuration splits (ABI, density, language) "
                         "that were not in the input. Provide the full split set (.apks/.xapk/.apkm, "
                         "or every APK pulled with `adb shell pm path`).", ST_NONE))
    elif pkg.splits:
        f.append(Finding("splits", INFO, "packaging", f"{len(pkg.splits)} split APK(s)",
                         ", ".join(s.info.split or "?" for s in pkg.splits)
                         + ". Each is patched and signed with the same key; install them together.",
                         ST_NONE))

    # ---- native code --------------------------------------------------------
    abis: Counter[str] = Counter()
    for a in pkg.apks:
        for n in a.zip().namelist():
            if n.startswith("lib/") and n.endswith(".so") and n.count("/") >= 2:
                abis[n.split("/")[1]] += 1
    if abis:
        listed = ", ".join(f"{k} ({v} libs)" for k, v in sorted(abis.items()))
        arm = {"arm64-v8a", "armeabi-v7a"} & set(abis)
        f.append(Finding("abis", INFO if arm else BLOCKER, "native",
                         "Native code ABIs", listed + (
                             "" if arm else ". No ARM libraries: almost all phones are ARM, so the "
                             "app's native code cannot load there. A different build is needed."),
                         ST_NONE if arm else ST_NOT_REPRODUCIBLE))

    # ---- code-level markers (dex string tables) -----------------------------
    browser_auth = []
    for el in root.iter("intent-filter"):
        acts = {a.get("name") for a in el.iter("action")}
        if "android.intent.action.VIEW" not in acts:
            continue
        for d in el.iter("data"):
            scheme, host = d.get("scheme"), d.get("host")
            if scheme and scheme not in ("http", "https") and host and "auth" in str(host).lower():
                browser_auth.append(f"{scheme}://{host}")
    if browser_auth:
        f.append(Finding("auth-browser", INFO, "account", "Browser-based sign-in callback present",
                         "The app receives sign-in results through a custom-scheme link opened by "
                         "the browser. That flow does not depend on the app's package name or "
                         "signing key, so it should keep working after renaming (unverified).",
                         ST_INVESTIGATE, [f"manifest intent-filter {x}" for x in browser_auth]))
    if "Landroid/webkit/WebView;" in all_strings and any(x.startswith("https://127.0.0.1") for x in all_strings):
        f.append(Finding("ui-webview", INFO, "phone-ui", "Main UI is a local web app in a WebView",
                         "The app shows a web UI served from 127.0.0.1 inside a WebView. Phone "
                         "layout work therefore means adapting that web UI (e.g. injected CSS), "
                         "not only native layouts.", ST_PLANNED))

    hits = table.find_prefixes(list(_AUTH_MARKERS) + list(_INTEGRITY_MARKERS))
    for marker, label in _AUTH_MARKERS.items():
        if marker in hits:
            f.append(Finding(
                f"auth-{marker}", INFO if browser_auth else WARNING, "account", f"Uses {label}",
                "Google sign-in for Android apps is registered against the app's package name "
                "and signing-certificate fingerprint. MobiGravity changes both, so this sign-in "
                "path is expected to be rejected for the patched app. Browser-based sign-in, if "
                "the app offers it, is not tied to the package"
                + (" (and this app has one, see above)" if browser_auth else "")
                + ". MobiGravity does not work around authentication.", ST_INVESTIGATE, [f"dex string table: {', '.join(hits[marker])}"]))
    for marker, label in _INTEGRITY_MARKERS.items():
        if marker in hits:
            f.append(Finding(
                f"integrity-{marker}", WARNING, "account", f"Uses {label}",
                "Integrity verdicts identify re-signed apps by design. If the service enforces "
                "them, it will refuse the patched app. MobiGravity does not bypass integrity "
                "checks.", ST_NOT_REPRODUCIBLE, [f"dex string table: {', '.join(hits[marker])}"]))

    term = {m: table.containing(m, limit=5) for m in _TERMINAL_MARKERS}
    term = {k: v for k, v in term.items() if v}
    if term:
        f.append(Finding("terminal-code", WARNING, "terminal",
                         "Code references the Android Terminal / Virtualization stack",
                         "The app talks to the AVF-based Linux terminal. On Googlebook OS this is "
                         "a privileged integration; on stock Android only privileged system apps "
                         "(such as the platform Terminal app) can drive that VM. See docs/COMPATIBILITY.md for the plan.",
                         ST_PLANNED, [f"{k}: {v[0]}" for k, v in term.items()]))

    own = table.containing(info.package, limit=200)
    if own:
        f.append(Finding("self-references", INFO, "identity",
                         f"Code mentions its own package name ({len(own)}{'+' if len(own) >= 200 else ''} strings)",
                         "After renaming, Context.getPackageName() returns com.mobi.gravity. Code "
                         "that compares against, or builds intents and URIs from, the original "
                         "name may behave differently. Review the samples.",
                         ST_INVESTIGATE, own[:8]))
    return f


def summarize(findings: list[Finding]) -> dict:
    c = Counter(x.severity for x in findings)
    return {"blockers": c[BLOCKER], "warnings": c[WARNING], "info": c[INFO]}


def to_dicts(findings: list[Finding]) -> list[dict]:
    return [asdict(x) for x in findings]


def to_markdown(findings: list[Finding]) -> str:
    order = {BLOCKER: 0, WARNING: 1, INFO: 2}
    lines = ["| Severity | Area | Finding | MobiGravity |", "|---|---|---|---|"]
    for x in sorted(findings, key=lambda x: (order[x.severity], x.area, x.id)):
        lines.append(f"| {x.severity} | {x.area} | **{x.title}** — {x.detail} | {x.status} |")
    return "\n".join(lines) + "\n"
