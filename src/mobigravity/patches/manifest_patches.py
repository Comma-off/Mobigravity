# SPDX-License-Identifier: LGPL-3.0-or-later
"""Small manifest-level patches."""

from __future__ import annotations

from ..axml import ANDROID_NS, TYPE_STRING, Attribute, Element
from .base import Patch, PatchContext, PatchResult, WorkingApk

ATTR_VALUE = 0x01010024  # android:value


class AppLabelPatch(Patch):
    id = "app-label"
    title = "MobiGravity app name"
    description = (
        "Sets the launcher name to 'MobiGravity' so the patched app is never mistaken for "
        "Google's original. Applies to <application> and to launcher activities/aliases that "
        "set their own label (a launcher entry's own label takes precedence over the app's).")
    base_only = True

    def apply(self, ctx: PatchContext, apk: WorkingApk) -> PatchResult:
        res = PatchResult()
        root = apk.manifest.root
        app = next(root.iter("application"), None)
        if app is None:
            res.warnings.append("no <application> element; label not changed")
            return res
        app.set_string("label", ctx.app_label)
        res.changes.append(f"application label -> {ctx.app_label}")
        for el in app.elements():
            if el.name not in ("activity", "activity-alias") or el.find_attr("label") is None:
                continue
            for f in el.iter("intent-filter"):
                cats = {c.get("name") for c in f.iter("category")}
                if "android.intent.category.LAUNCHER" in cats:
                    el.set_string("label", ctx.app_label)
                    res.changes.append(f"launcher label on {el.get('name')} -> {ctx.app_label}")
                    break
        return res


# screenOrientation enum values (frameworks/base attrs.xml)
_LANDSCAPE_LOCKS = {0: "landscape", 6: "sensorLandscape", 8: "reverseLandscape", 11: "userLandscape"}


class UnlockOrientationPatch(Patch):
    id = "unlock-orientation"
    title = "Allow portrait on phones"
    description = (
        "Removes android:screenOrientation from activities that are locked to a landscape "
        "orientation, which makes them unusable on phones held upright. Portrait locks and "
        "unlocked activities are left alone. Does nothing if no activity is landscape-locked.")
    base_only = True

    def apply(self, ctx: PatchContext, apk: WorkingApk) -> PatchResult:
        res = PatchResult()
        for el in apk.manifest.root.iter():
            if el.name not in ("activity", "activity-alias"):
                continue
            a = el.find_attr("screenOrientation")
            if a is not None and a.type != TYPE_STRING and a.data in _LANDSCAPE_LOCKS:
                el.remove_attr("screenOrientation")
                res.changes.append(
                    f"{el.get('name')}: removed screenOrientation={_LANDSCAPE_LOCKS[a.data]}")
        if not res.changes:
            res.changes.append("no landscape-locked activities; nothing changed")
        return res


class OptionalSharedLibrariesPatch(Patch):
    id = "optional-shared-libraries"
    title = "Make shared-library requirements optional"
    description = (
        "Sets android:required=false on <uses-library> and <uses-native-library> entries, so "
        "the package manager does not refuse installation on devices without those "
        "libraries. Off by default: if the app's code uses a missing library without checking "
        "first, it will crash at that point instead. Enable only after diagnostics show the "
        "library is the install blocker.")
    default_enabled = False
    base_only = True

    def apply(self, ctx: PatchContext, apk: WorkingApk) -> PatchResult:
        res = PatchResult()
        for tag in ("uses-library", "uses-native-library"):
            for el in apk.manifest.root.iter(tag):
                req = el.get("required")
                if req is None or req is True:
                    el.set_int("required", 0, type_=0x12)
                    res.changes.append(f"{tag} {el.get('name')}: required -> false")
        if not res.changes:
            res.changes.append("no required shared libraries; nothing changed")
        return res


class MarkerPatch(Patch):
    id = "mobigravity-marker"
    title = "MobiGravity build marker"
    description = (
        "Adds <meta-data> entries recording the MobiGravity version, the original package "
        "and the patches applied. This keeps a visible line between original and modified "
        "components, and lets diagnostics and future MobiGravity runtime code detect a patched "
        "build.")
    required = True
    base_only = True

    def apply(self, ctx: PatchContext, apk: WorkingApk) -> PatchResult:
        res = PatchResult()
        app = next(apk.manifest.root.iter("application"), None)
        if app is None:
            res.warnings.append("no <application> element; marker not added")
            return res
        values = {
            "com.mobi.gravity.PATCHER_VERSION": ctx.patcher_version,
            "com.mobi.gravity.ORIGINAL_PACKAGE": ctx.original_package,
            "com.mobi.gravity.PATCHES": ",".join(ctx.options.get("applied_patch_ids", [])),
        }
        app.children = [c for c in app.children if not (
            isinstance(c, Element) and c.name == "meta-data"
            and str(c.get("name", default="")).startswith("com.mobi.gravity."))]
        for k, v in values.items():
            el = Element(ns=None, name="meta-data", line=app.line)
            el.attributes = [
                Attribute(ANDROID_NS, "name", 0x01010003, TYPE_STRING, 0, string=k, raw=k),
                Attribute(ANDROID_NS, "value", ATTR_VALUE, TYPE_STRING, 0, string=v, raw=v),
            ]
            app.children.append(el)
            res.changes.append(f"meta-data {k}={v}")
        return res
