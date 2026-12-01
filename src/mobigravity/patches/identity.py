# SPDX-License-Identifier: LGPL-3.0-or-later
"""Give the patched app its own identity (com.mobi.gravity) so it installs next to the original."""

from __future__ import annotations

from ..axml import ANDROID_NS, TYPE_STRING, Element
from ..manifest import COMPONENT_TAGS
from .base import Patch, PatchContext, PatchResult, WorkingApk

# Attributes whose value is a class name that the platform resolves against the manifest
# package when it starts with "." or contains no dot.
_CLASS_ATTRS = {
    "application": ("name", "backupAgent", "appComponentFactory", "zygotePreloadName"),
    "activity": ("name", "parentActivityName"),
    "activity-alias": ("name", "targetActivity", "parentActivityName"),
    "service": ("name",),
    "receiver": ("name",),
    "provider": ("name",),
    "instrumentation": ("name",),
}
_PERMISSION_DECL_TAGS = ("permission", "permission-group", "permission-tree")
_PERMISSION_REF_ATTRS = ("permission", "readPermission", "writePermission")


def _with_prefix(value: str, old: str, new: str) -> str | None:
    """Return value with the old package prefix replaced, or None if it has none."""
    if value == old:
        return new
    if value.startswith(old + ".") or value.startswith(old + ":"):
        return new + value[len(old):]
    return None


class PackageIdentityPatch(Patch):
    id = "package-identity"
    title = "Separate application ID"
    description = (
        "Changes the manifest package to com.mobi.gravity and renames everything that must be "
        "unique per device (provider authorities, app-defined permissions, process and task "
        "names) so the result installs alongside the original Antigravity. Java/Kotlin class "
        "names are not changed; relative class names are expanded to absolute ones first.")
    required = True

    def apply(self, ctx: PatchContext, apk: WorkingApk) -> PatchResult:
        res = PatchResult()
        old, new = ctx.original_package, ctx.new_package
        root = apk.manifest.root
        if root.get("package", ns=None) != old:
            raise ValueError(f"{apk.name}: manifest package is not {old}")

        # 1. Expand relative class names before the package changes underneath them.
        for el in root.iter():
            for attr_name in _CLASS_ATTRS.get(el.name, ()):
                a = el.find_attr(attr_name)
                if a is None or a.type != TYPE_STRING or not a.string:
                    continue
                v = a.string
                full = old + v if v.startswith(".") else (f"{old}.{v}" if "." not in v else v)
                if full != v:
                    el.set_string(attr_name, full)
                    res.changes.append(f"{el.name}@{attr_name}: {v} -> {full}")

        # 2. App-defined permissions (declared in this manifest with our prefix).
        renamed_perms: dict[str, str] = {}
        for el in root.iter():
            if el.name in _PERMISSION_DECL_TAGS:
                name = el.get("name")
                if isinstance(name, str):
                    nn = _with_prefix(name, old, new)
                    if nn:
                        renamed_perms[name] = nn
        for el in root.iter():
            targets = ("name",) if el.name in _PERMISSION_DECL_TAGS + (
                "uses-permission", "uses-permission-sdk-23") else _PERMISSION_REF_ATTRS
            if el.name in COMPONENT_TAGS or el.name == "application" or el.name == "path-permission":
                targets = _PERMISSION_REF_ATTRS
            for attr_name in targets:
                v = el.get(attr_name)
                if isinstance(v, str) and v in renamed_perms:
                    el.set_string(attr_name, renamed_perms[v])
                    res.changes.append(f"{el.name}@{attr_name}: {v} -> {renamed_perms[v]}")

        # 3. Provider authorities must be unique on the device. An authority that the app's
        #    code also hard-codes cannot be renamed by a manifest patch without breaking the
        #    code that uses it (e.g. FileProvider.getUriForFile throws for an unknown
        #    authority). Policy "keep-hardcoded" (default) leaves those unchanged, which
        #    keeps the feature working but means MobiGravity cannot be installed on a device
        #    that also has the original app. "rename-all" renames them anyway.
        policy = ctx.options.get("authority_policy", "keep-hardcoded")
        # Only providers the app declares; <queries><provider> entries name other apps' providers.
        app = next(root.iter("application"), None)
        declared = [e for e in app.iter("provider")] if app is not None else []
        for el in declared:
            v = el.get("authorities")
            if not isinstance(v, str):
                continue
            parts, changed = [], False
            for auth in v.split(";"):
                nn = _with_prefix(auth, old, new)
                hardcoded = auth in ctx.dex_strings or any(
                    x.startswith(f"content://{auth}/") for x in ctx.dex_strings if x.startswith("content://"))
                if nn and hardcoded and policy == "keep-hardcoded":
                    parts.append(auth)
                    res.warnings.append(
                        f"authority '{auth}' is hard-coded in the app's code, so it was kept to "
                        "keep that feature working. The result cannot be installed on a device "
                        "that also has the original Antigravity (use --rename-all-authorities to "
                        "rename it anyway and break the feature instead).")
                elif nn:
                    parts.append(nn)
                    changed = True
                    if hardcoded:
                        res.warnings.append(
                            f"authority '{auth}' is also hard-coded in the app's code; code that "
                            "uses that string will not reach the renamed provider. Needs a "
                            "code-level patch (see docs/IMPLEMENTATION_PLAN.md).")
                else:
                    parts.append(auth)
                    if auth:
                        res.warnings.append(
                            f"authority '{auth}' does not start with {old} and was left unchanged; "
                            "installing next to the original app will fail if both declare it.")
            if changed:
                nv = ";".join(parts)
                el.set_string("authorities", nv)
                res.changes.append(f"provider authorities: {v} -> {nv}")

        # 4. Fully qualified process names and task affinities.
        for el in root.iter():
            for attr_name in ("process", "taskAffinity"):
                v = el.get(attr_name)
                if isinstance(v, str):
                    nn = _with_prefix(v, old, new)
                    if nn:
                        el.set_string(attr_name, nn)
                        res.changes.append(f"{el.name}@{attr_name}: {v} -> {nn}")

        # 5. Instrumentation pointing at ourselves.
        for el in root.iter("instrumentation"):
            if el.get("targetPackage") == old:
                el.set_string("targetPackage", new)

        # 6. Play source-stamp meta-data describes Google's signed distribution build; the
        #    stamp itself is dropped with the old signature, so drop the claim too.
        app = next(root.iter("application"), None)
        if app is not None:
            kept = [c for c in app.children if not (
                isinstance(c, Element) and c.name == "meta-data"
                and str(c.get("name", default="")).startswith("com.android.stamp."))]
            if len(kept) != len(app.children):
                app.children = kept
                res.changes.append("removed Play source-stamp meta-data")

        # 7. Finally the package itself.
        root.set_string("package", new, ns=None)
        res.changes.append(f"manifest package: {old} -> {new}")

        if root.get("sharedUserId") is not None:
            res.warnings.append("manifest declares android:sharedUserId; this was left unchanged")
        return res
