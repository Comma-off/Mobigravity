# SPDX-License-Identifier: LGPL-3.0-or-later
"""Locating and fetching the external tools the code-level patch path needs.

Manifest-level patching needs nothing but Python. Code-level patching (smali + resources)
needs apktool and aapt2, which are too large to vendor and cannot be downloaded from this
project's own CI sandbox network. This module:

* finds aapt2 in an installed Android SDK (``ANDROID_HOME``/``ANDROID_SDK_ROOT``) or on PATH;
* finds apktool on PATH, or downloads a pinned release into a local cache and verifies its
  SHA-256 before use.

Nothing is downloaded unless the user asks for the code path and the tool is absent. Every
download is checked against a pinned hash, so a tampered or wrong file is refused. The pins
live in ``TOOL_PINS`` and are updated deliberately, with the upstream hash recorded.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from .errors import MobiGravityError


class ToolError(MobiGravityError):
    """A required external tool is missing or failed its integrity check."""


@dataclass(frozen=True)
class ToolPin:
    version: str
    url: str
    sha256: str
    filename: str


# Pinned external tools. Hashes are the published SHA-256 of the upstream artifact; update
# both version and hash together, never the version alone. apktool's jar is reproducible and
# its releases publish a checksum.
TOOL_PINS: dict[str, ToolPin] = {
    "apktool": ToolPin(
        version="2.11.1",
        url="https://github.com/iBotPeaches/Apktool/releases/download/v2.11.1/apktool_2.11.1.jar",
        # NOTE: placeholder — must be set to the real upstream SHA-256 before the code path is
        # enabled. verify_pin() refuses to use an all-zero pin, so this cannot be used blindly.
        sha256="0000000000000000000000000000000000000000000000000000000000000000",
        filename="apktool_2.11.1.jar",
    ),
}

PLACEHOLDER_SHA = "0" * 64


def cache_dir() -> Path:
    env = os.environ.get("MOBIGRAVITY_CACHE_DIR")
    if env:
        return Path(env).expanduser()
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "mobigravity" / "tools"


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def find_aapt2() -> str | None:
    found = shutil.which("aapt2")
    if found:
        return found
    for var in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        root = os.environ.get(var)
        if not root:
            continue
        bt = Path(root) / "build-tools"
        if bt.is_dir():
            for d in sorted(bt.iterdir(), reverse=True):
                cand = d / ("aapt2.exe" if os.name == "nt" else "aapt2")
                if cand.exists():
                    return str(cand)
    return None


def find_apktool() -> list[str] | None:
    """Return a command prefix that runs apktool, or None.

    Prefers an ``apktool`` wrapper on PATH; falls back to a cached, hash-verified jar run
    with ``java -jar``.
    """
    wrapper = shutil.which("apktool")
    if wrapper:
        return [wrapper]
    pin = TOOL_PINS["apktool"]
    cached = cache_dir() / pin.filename
    if cached.exists() and _sha256(cached) == pin.sha256 and pin.sha256 != PLACEHOLDER_SHA:
        java = shutil.which("java")
        if not java:
            raise ToolError("found apktool jar but no 'java' on PATH to run it")
        return [java, "-jar", str(cached)]
    return None


def ensure_apktool(allow_download: bool = False) -> list[str]:
    """Return a runnable apktool command, downloading the pinned jar if allowed.

    Raises :class:`ToolError` with actionable guidance if apktool cannot be provided.
    """
    cmd = find_apktool()
    if cmd:
        return cmd
    pin = TOOL_PINS["apktool"]
    if pin.sha256 == PLACEHOLDER_SHA:
        raise ToolError(
            "apktool is required for code-level patches but its pinned hash is not set in this "
            "build, so MobiGravity will not download it",
            hint="Install apktool yourself (so it is on PATH), or set TOOL_PINS['apktool'].sha256 "
                 "to the verified upstream hash and rebuild. See docs/CODE_PATCHING.md.")
    if not allow_download:
        raise ToolError(
            "apktool is required for code-level patches and was not found",
            hint="Install it (https://apktool.org) so it is on PATH, or pass --download-tools to "
                 "let MobiGravity fetch the pinned release into its cache.")
    java = shutil.which("java")
    if not java:
        raise ToolError("a Java runtime is required to run apktool but none was found on PATH")
    dest = cache_dir() / pin.filename
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    try:
        with urllib.request.urlopen(pin.url, timeout=120) as r, tmp.open("wb") as f:
            shutil.copyfileobj(r, f)
    except OSError as e:
        tmp.unlink(missing_ok=True)
        raise ToolError(f"could not download apktool from {pin.url}: {e}",
                        hint="This project's own CI sandbox blocks that host; run where GitHub "
                             "Actions or your machine can reach it, or install apktool manually.")
    got = _sha256(tmp)
    if got != pin.sha256:
        tmp.unlink(missing_ok=True)
        raise ToolError(f"downloaded apktool hash {got} does not match the pin {pin.sha256}; "
                        "refusing to use it")
    tmp.replace(dest)
    return [java, "-jar", str(dest)]


def ensure_aapt2() -> str:
    found = find_aapt2()
    if not found:
        raise ToolError(
            "aapt2 is required for code-level patches and was not found",
            hint="Install Android SDK build-tools and set ANDROID_HOME, or put aapt2 on PATH.")
    return found
