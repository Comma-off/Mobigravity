# SPDX-License-Identifier: LGPL-3.0-or-later
"""Code-level patch orchestration: decode → transform → rebuild, then hand back to signing.

This wraps apktool. It is deliberately thin; the testable logic (locating code) lives in
:mod:`mobigravity.smali`. The decode/rebuild round-trip is validated in CI against a public
APK, because apktool and aapt2 cannot run in this project's own sandbox.

A ``CodePatch`` operates on the decoded project directory. Patches must be idempotent enough
to fail loudly: if an anchor is missing, raise, do not guess.
"""

from __future__ import annotations

import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from . import tools
from .errors import PatchError


@dataclass
class CodePatchContext:
    original_package: str
    new_package: str
    options: dict = field(default_factory=dict)


@dataclass
class CodePatchResult:
    changes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


class CodePatch:
    id: str = ""
    title: str = ""
    description: str = ""
    experimental: bool = True      # code patches start experimental until device-tested

    def apply(self, ctx: CodePatchContext, project_dir: Path) -> CodePatchResult:  # pragma: no cover
        raise NotImplementedError


@dataclass
class DecodeOptions:
    allow_download: bool = False
    # apktool -r keeps resources compiled (no res/ decode); we only touch smali, so this is
    # faster and avoids aapt2 re-encoding the whole resource table.
    resources: bool = False


def _run(cmd: list[str], what: str) -> None:
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise PatchError(f"{what} failed:\n{(r.stderr or r.stdout).strip()[:4000]}")


def decode(apk_path: Path, out_dir: Path, opts: DecodeOptions) -> None:
    apktool = tools.ensure_apktool(opts.allow_download)
    cmd = apktool + ["decode", "--force", "--output", str(out_dir)]
    if not opts.resources:
        cmd += ["--no-res"]
    cmd.append(str(apk_path))
    _run(cmd, "apktool decode")


def build(project_dir: Path, out_apk: Path, opts: DecodeOptions) -> None:
    apktool = tools.ensure_apktool(opts.allow_download)
    cmd = apktool + ["build", "--force-all", "--output", str(out_apk)]
    if opts.resources:
        # Resource rebuilds need aapt2; wire the SDK one in when a patch first needs res/.
        raise PatchError("resource-level code patches are not implemented yet; only smali "
                         "patches (resources=False) are supported")
    cmd += ["--no-res", str(project_dir)]
    _run(cmd, "apktool build")


def apply_code_patches(apk_bytes: bytes, patches: list[CodePatch], ctx: CodePatchContext,
                       opts: DecodeOptions, log=lambda m: None) -> tuple[bytes, dict]:
    """Decode `apk_bytes`, run each patch, rebuild, and return the unsigned rebuilt APK.

    The caller aligns and signs the result through the normal pipeline. Raises PatchError on
    any failure; nothing partial is returned.
    """
    patch_log: dict[str, dict] = {}
    with tempfile.TemporaryDirectory() as td:
        t = Path(td)
        src = t / "in.apk"
        src.write_bytes(apk_bytes)
        proj = t / "proj"
        log("      apktool decode")
        decode(src, proj, opts)
        for p in patches:
            log(f"      code patch: {p.id}")
            res = p.apply(ctx, proj)
            patch_log[p.id] = {"changes": res.changes, "warnings": res.warnings}
            if not res.changes:
                raise PatchError(f"code patch '{p.id}' made no changes; its anchor may be gone "
                                 "in this version. Refusing to continue.")
        out = t / "out.apk"
        log("      apktool build")
        build(proj, out, opts)
        return out.read_bytes(), patch_log
