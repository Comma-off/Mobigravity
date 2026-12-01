# SPDX-License-Identifier: LGPL-3.0-or-later
"""Loading the user's input: a single APK, or a bundle of split APKs (.apks/.xapk/.apkm/.zip).

Nothing here writes to the input. Each APK is read fully into memory and handled as bytes
from then on, so the original file can never be modified in place.
"""

from __future__ import annotations

import hashlib
import io
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from . import axml
from .errors import InputError
from .manifest import ManifestInfo

MAX_INPUT_BYTES = 2 * 1024 ** 3  # refuse absurd inputs rather than exhausting memory


@dataclass
class ApkFile:
    """One APK (a base APK or a configuration/feature split)."""

    name: str              # file name inside the bundle, or the input file name
    data: bytes
    manifest_doc: axml.Document
    info: ManifestInfo

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.data).hexdigest()

    @property
    def is_base(self) -> bool:
        return self.info.split is None

    def zip(self) -> zipfile.ZipFile:
        return zipfile.ZipFile(io.BytesIO(self.data))


@dataclass
class InputPackage:
    """Everything loaded from the user's input file."""

    source: Path
    source_sha256: str
    kind: str                          # "apk" or "bundle"
    apks: list[ApkFile] = field(default_factory=list)

    @property
    def base(self) -> ApkFile:
        return next(a for a in self.apks if a.is_base)

    @property
    def splits(self) -> list[ApkFile]:
        return [a for a in self.apks if not a.is_base]


def _load_apk(name: str, data: bytes) -> ApkFile:
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise InputError(f"{name} is not a valid ZIP/APK file ({e})") from None
    try:
        bad = z.testzip()
    except Exception as e:  # zlib errors surface as various types
        raise InputError(f"{name} is corrupt: {e}") from None
    if bad is not None:
        raise InputError(f"{name} is corrupt: CRC mismatch in {bad}",
                         hint="Download or pull the APK again.")
    try:
        raw = z.read("AndroidManifest.xml")
    except KeyError:
        raise InputError(f"{name} has no AndroidManifest.xml, so it is not an APK") from None
    doc = axml.parse(raw)
    return ApkFile(name=name, data=data, manifest_doc=doc, info=ManifestInfo.from_document(doc))


def load(path: str | Path) -> InputPackage:
    """Load an APK or split-APK bundle from a local path."""
    p = Path(path).expanduser()
    if not p.is_file():
        raise InputError(f"input file not found: {p}")
    size = p.stat().st_size
    if size > MAX_INPUT_BYTES:
        raise InputError(f"input file is {size} bytes, larger than the {MAX_INPUT_BYTES}-byte limit")
    data = p.read_bytes()
    digest = hashlib.sha256(data).hexdigest()

    try:
        outer = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise InputError(f"{p.name} is not an APK or APK bundle (not a ZIP file)") from None

    names = outer.namelist()
    if "AndroidManifest.xml" in names:
        return InputPackage(p, digest, "apk", [_load_apk(p.name, data)])

    apk_names = sorted(n for n in names if n.lower().endswith(".apk") and not n.endswith("/"))
    if not apk_names:
        raise InputError(
            f"{p.name} contains neither AndroidManifest.xml nor any .apk files",
            hint="Provide the Antigravity .apk, or a split bundle (.apks, .xapk, .apkm).")
    apks = [_load_apk(n, outer.read(n)) for n in apk_names]
    pkg = InputPackage(p, digest, "bundle", apks)
    _check_bundle(pkg)
    return pkg


def _check_bundle(pkg: InputPackage) -> None:
    bases = [a for a in pkg.apks if a.is_base]
    if len(bases) != 1:
        raise InputError(
            f"bundle contains {len(bases)} base APKs; expected exactly one",
            hint="Some bundle formats include a 'standalone' universal APK next to splits. "
                 "Extract the one you want and pass it directly.")
    pkgs = {a.info.package for a in pkg.apks}
    if len(pkgs) != 1:
        raise InputError(f"bundle mixes several packages: {', '.join(sorted(pkgs))}")
    codes = {a.info.version_code for a in pkg.apks}
    if len(codes) != 1:
        raise InputError("splits in the bundle have different versionCodes; they would not install together")
