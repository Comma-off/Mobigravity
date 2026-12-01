# SPDX-License-Identifier: LGPL-3.0-or-later
"""Turn a base APK plus its configuration splits into one universal APK.

Only configuration splits (ABI, density, language) are supported: they add files and
resource configurations, never code or components. Feature splits are refused.
"""

from __future__ import annotations

from . import arsc, zipbuild
from .axml import Element
from .errors import PatchError
from .patches import WorkingApk

_SKIP = ("AndroidManifest.xml", "resources.arsc", "stamp-cert-sha256")
_SPLIT_ROOT_ATTRS = ("requiredSplitTypes", "splitTypes", "isSplitRequired", "isFeatureSplit")
_SPLIT_META = ("com.android.vending.splits.required", "com.android.vending.splits")


def merge(base: WorkingApk, splits: list[WorkingApk]) -> tuple[WorkingApk, list[str]]:
    log: list[str] = []
    for s in splits:
        if s.manifest.root.get("isFeatureSplit"):
            raise PatchError(f"{s.name} is a feature split; only configuration splits can be merged")
        if any(e.name.startswith("classes") and e.name.endswith(".dex") for e in s.entries):
            raise PatchError(f"{s.name} contains code; refusing to merge it")

    names = {e.name for e in base.entries}
    entries = list(base.entries)
    for s in splits:
        added = 0
        for e in s.entries:
            if e.name in _SKIP or e.name.startswith("META-INF/"):
                continue
            if e.name in names:
                raise PatchError(f"{s.name} and the base both contain {e.name}")
            names.add(e.name)
            entries.append(e)
            added += 1
        log.append(f"{s.name}: {added} file(s) added")

    base_arsc = base.entry("resources.arsc")
    split_arscs = [s.entry("resources.arsc").data for s in splits if s.entry("resources.arsc")]
    if base_arsc and split_arscs:
        merged = arsc.merge(base_arsc.data, split_arscs)
        n = arsc.verify_merge(base_arsc.data, split_arscs, merged)
        _check_no_duplicate_configs(merged)
        base_arsc.data = merged
        log.append(f"resources.arsc: {len(split_arscs)} split table(s) merged, {n} entries verified")

    root = base.manifest.root
    for a in _SPLIT_ROOT_ATTRS:
        if root.remove_attr(a):
            log.append(f"manifest: removed android:{a}")
    app = next(root.iter("application"), None)
    if app is not None:
        before = len(app.children)
        app.children = [c for c in app.children if not (
            isinstance(c, Element) and c.name == "meta-data" and c.get("name") in _SPLIT_META)]
        if len(app.children) != before:
            log.append("manifest: removed Play split meta-data")
    return WorkingApk(base.name, True, base.manifest, entries), log


def _check_no_duplicate_configs(buf: bytes) -> None:
    import struct
    t = arsc.parse(buf)
    for pkg in t.packages:
        seen = set()
        for c in pkg.chunks:
            if struct.unpack_from("<H", c, 0)[0] != arsc.RES_TABLE_TYPE_TYPE:
                continue
            key = arsc.type_chunk_id_and_config(c)
            if key in seen:
                raise PatchError("merged resource table has two chunks for the same type and "
                                 "configuration; the runtime would ignore one of them")
            seen.add(key)
