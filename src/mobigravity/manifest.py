# SPDX-License-Identifier: LGPL-3.0-or-later
"""A read-only summary of an AndroidManifest.xml, used for validation and diagnostics."""

from __future__ import annotations

from dataclasses import dataclass, field

from . import axml
from .axml import ANDROID_NS

COMPONENT_TAGS = ("activity", "activity-alias", "service", "receiver", "provider")


@dataclass
class Component:
    tag: str
    name: str
    exported: bool | None
    permission: str | None
    authorities: list[str] = field(default_factory=list)
    is_launcher: bool = False
    screen_orientation: int | None = None


@dataclass
class ManifestInfo:
    package: str
    version_code: int | None
    version_name: str | None
    split: str | None
    min_sdk: int | None
    target_sdk: int | None
    shared_user_id: str | None
    uses_permissions: list[str]
    declared_permissions: list[str]
    uses_features: list[tuple[str, bool]]          # (name, required)
    uses_libraries: list[tuple[str, bool]]         # (name, required)
    uses_native_libraries: list[tuple[str, bool]]
    application_name: str | None
    components: list[Component]
    meta_data: dict[str, str | int | bool | None]
    extract_native_libs: bool | None

    @staticmethod
    def from_document(doc: axml.Document) -> "ManifestInfo":
        root = doc.root
        if root.name != "manifest":
            raise ValueError("root element is not <manifest>")
        package = root.get("package", ns=None) or ""
        vc = root.get("versionCode")
        sdk = next(root.iter("uses-sdk"), None)
        app = next(root.iter("application"), None)

        def full(name: str | None) -> str | None:
            if not name:
                return name
            if name.startswith("."):
                return package + name
            if "." not in name:
                return f"{package}.{name}"
            return name

        comps: list[Component] = []
        meta: dict = {}
        if app is not None:
            for el in app.elements():
                if el.name == "meta-data":
                    meta[el.get("name") or ""] = el.get("value")
                if el.name not in COMPONENT_TAGS:
                    continue
                auth = el.get("authorities")
                launcher = False
                for f in el.iter("intent-filter"):
                    acts = {a.get("name") for a in f.iter("action")}
                    cats = {c.get("name") for c in f.iter("category")}
                    if "android.intent.action.MAIN" in acts and "android.intent.category.LAUNCHER" in cats:
                        launcher = True
                so = el.find_attr("screenOrientation")
                comps.append(Component(
                    tag=el.name,
                    name=full(el.get("name")) or "",
                    exported=el.get("exported"),
                    permission=el.get("permission"),
                    authorities=[a for a in (auth.split(";") if isinstance(auth, str) else []) if a],
                    is_launcher=launcher,
                    screen_orientation=None if so is None else so.data,
                ))

        def features(tag: str) -> list[tuple[str, bool]]:
            out = []
            for el in root.iter(tag):
                name = el.get("name")
                if name is None:
                    continue  # e.g. <uses-feature android:glEsVersion=...>
                req = el.get("required")
                out.append((name, True if req is None else bool(req)))
            return out

        return ManifestInfo(
            package=package,
            version_code=vc if isinstance(vc, int) else None,
            version_name=root.get("versionName"),
            split=root.get("split", ns=None),
            min_sdk=_int(sdk.get("minSdkVersion")) if sdk is not None else None,
            target_sdk=_int(sdk.get("targetSdkVersion")) if sdk is not None else None,
            shared_user_id=root.get("sharedUserId"),
            uses_permissions=[e.get("name") for e in root.iter("uses-permission") if e.get("name")]
            + [e.get("name") for e in root.iter("uses-permission-sdk-23") if e.get("name")],
            declared_permissions=[e.get("name") for e in root.iter("permission") if e.get("name")],
            uses_features=features("uses-feature"),
            uses_libraries=features("uses-library"),
            uses_native_libraries=features("uses-native-library"),
            application_name=full(app.get("name")) if app is not None else None,
            components=comps,
            meta_data=meta,
            extract_native_libs=app.get("extractNativeLibs") if app is not None else None,
        )


def _int(v) -> int | None:
    if isinstance(v, int) and not isinstance(v, bool):
        return v
    if isinstance(v, str) and v.isdigit():
        return int(v)  # codename-style strings are left as None
    return None
