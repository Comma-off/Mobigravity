# SPDX-License-Identifier: LGPL-3.0-or-later
"""Patch registry. Order matters: patches run in the order listed here."""

from __future__ import annotations

from ..errors import PatchError
from .base import Patch, PatchContext, PatchResult, WorkingApk
from .identity import PackageIdentityPatch
from .manifest_patches import (AppLabelPatch, MarkerPatch, OptionalSharedLibrariesPatch,
                               UnlockOrientationPatch)

ALL_PATCHES: list[Patch] = [
    PackageIdentityPatch(),
    AppLabelPatch(),
    UnlockOrientationPatch(),
    OptionalSharedLibrariesPatch(),
    MarkerPatch(),  # last, so it can record which patches ran
]


def by_id() -> dict[str, Patch]:
    return {p.id: p for p in ALL_PATCHES}


def select(include: list[str] | None = None, exclude: list[str] | None = None) -> list[Patch]:
    """Default patches, plus `include`, minus `exclude`. Required patches cannot be excluded."""
    known = by_id()
    for pid in (include or []) + (exclude or []):
        if pid not in known:
            raise PatchError(f"unknown patch '{pid}'",
                             hint="Run `mobigravity list-patches` to see available patches.")
    for pid in exclude or []:
        if known[pid].required:
            raise PatchError(f"patch '{pid}' is required and cannot be excluded")
    chosen = []
    for p in ALL_PATCHES:
        on = p.required or (p.default_enabled or p.id in (include or []))
        if p.id in (exclude or []):
            on = False
        if on:
            chosen.append(p)
    return chosen


__all__ = ["ALL_PATCHES", "Patch", "PatchContext", "PatchResult", "WorkingApk", "by_id", "select"]
