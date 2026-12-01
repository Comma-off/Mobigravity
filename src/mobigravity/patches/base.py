# SPDX-License-Identifier: LGPL-3.0-or-later
"""Patch interface.

A patch receives a :class:`WorkingApk` (a mutable copy of one APK) and changes it. Patches
never see the user's original file. Each patch documents itself through ``id``, ``title``
and ``description``; docs/PATCHES.md is the long-form record of what each one does and why.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .. import axml, zipbuild


@dataclass
class WorkingApk:
    name: str
    is_base: bool
    manifest: axml.Document
    entries: list[zipbuild.Entry]

    def entry(self, name: str) -> zipbuild.Entry | None:
        return next((e for e in self.entries if e.name == name), None)


@dataclass
class PatchContext:
    original_package: str
    new_package: str
    app_label: str
    patcher_version: str
    # Dex string tables of the base APK, loaded lazily by the pipeline for patches that
    # need to warn about hard-coded references.
    dex_strings: frozenset[str] = frozenset()
    options: dict = field(default_factory=dict)


@dataclass
class PatchResult:
    changes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


class Patch:
    id: str = ""
    title: str = ""
    description: str = ""
    default_enabled: bool = True
    required: bool = False          # cannot be excluded (e.g. the package identity patch)
    base_only: bool = False         # skip configuration/feature splits

    def apply(self, ctx: PatchContext, apk: WorkingApk) -> PatchResult:  # pragma: no cover
        raise NotImplementedError
