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


class UserInitiatedTerminalPatch(CodePatch):
    id = "terminal-user-vm"
    title = "User-started Terminal VM (no MANAGE_TERMINAL)"
    description = (
        "On a stock phone the app cannot read the Terminal VM status through "
        "com.android.virtualization.terminal (that needs the privileged MANAGE_TERMINAL "
        "permission), so setup stops with a permission denial. This patch stops the app "
        "reading that guarded status: the VM-status method is rewritten to report the VM as "
        "installed and running, and the port-forward toggle (also guarded) becomes a no-op. "
        "The app then proceeds to its own SSH path. You must start the Linux VM yourself in "
        "Google's Terminal app first; MobiGravity never acquires or works around the "
        "permission. EXPERIMENTAL and untested: whether the app can then reach the VM over "
        "SSH without the permission is exactly what a device test tells us.")

    # String constants R8 keeps; each must occur in exactly one method.
    STATUS_ANCHOR = "getVmStatus"
    PORTFWD_ANCHOR = "setAutoPortForwardEnabled"

    def apply(self, ctx: CodePatchContext, project_dir: Path) -> CodePatchResult:
        from . import smali
        res = CodePatchResult()

        # 1. VM-status method: return a "installed + running" status object instead of calling
        #    the guarded provider. The status class is derived from the method's own return
        #    type, so no obfuscated name is hard-coded.
        try:
            path, span = smali.unique_method_for_constant(project_dir, self.STATUS_ANCHOR)
        except ValueError as e:
            raise PatchError(f"{self.id}: cannot locate the VM-status method ({e}). The app "
                             "version may differ from the one this patch was written for.")
        ret = smali.method_return_type(span.signature)
        if not (ret.startswith("L") and ret.endswith(";")):
            raise PatchError(f"{self.id}: VM-status method returns {ret}, not a status object; "
                             "refusing to patch.")
        if not smali.has_constructor(project_dir, ret, "(ZZZZ)V"):
            raise PatchError(f"{self.id}: status class {ret} has no (ZZZZ)V constructor; the "
                             "app's status model changed. Refusing to patch.")
        # new Status(isInstalled=true, isRunning=true, isInstalling=false, isForeground=true)
        body = [
            f"new-instance v0, {ret}",
            "const/4 v1, 0x1",
            "const/4 v2, 0x1",
            "const/4 v3, 0x0",
            "const/4 v4, 0x1",
            f"invoke-direct {{v0, v1, v2, v3, v4}}, {ret}-><init>(ZZZZ)V",
            "return-object v0",
        ]
        text = path.read_text(encoding="utf-8", errors="surrogatepass")
        path.write_text(smali.replace_method_body(text, span, 5, body),
                        encoding="utf-8", errors="surrogatepass")
        res.changes.append(f"{path.name}: VM-status method now reports installed+running "
                           f"(status class {ret}), no provider call")

        # 2. Port-forward toggle: make it a no-op (it also calls the guarded provider). Must be
        #    a void method; verified from its return type.
        try:
            path2, span2 = smali.unique_method_for_constant(project_dir, self.PORTFWD_ANCHOR)
        except ValueError as e:
            res.warnings.append(f"{self.id}: could not uniquely locate the port-forward toggle "
                                f"({e}); left it unchanged. It catches its own error, so this is "
                                "usually harmless.")
            return res
        if smali.method_return_type(span2.signature) != "V":
            res.warnings.append(f"{self.id}: port-forward toggle is not void; left unchanged.")
            return res
        # span2 was located after step 1 wrote e()'s file, so it reflects the current tree.
        text2 = path2.read_text(encoding="utf-8", errors="surrogatepass")
        path2.write_text(smali.replace_method_body(text2, span2, 0, ["return-void"]),
                         encoding="utf-8", errors="surrogatepass")
        res.changes.append(f"{path2.name}: port-forward toggle is now a no-op")

        # 3. The VM-status ContentObserver registration also opens the guarded provider. It
        #    lives in the same manager class (where getVmStatus is). Drop just that one
        #    instruction: the method still pushes the initial (now faked-running) status to
        #    its callback and returns its closer; the unused observer is harmless, and the
        #    returned closer's unregister on a never-registered observer is a no-op.
        OBSERVER_CALL = "registerContentObserver(Landroid/net/Uri;ZLandroid/database/ContentObserver;)V"
        mtext = path.read_text(encoding="utf-8", errors="surrogatepass")
        try:
            ospan = smali.method_with_substring(mtext, "registerContentObserver")
        except ValueError as e:
            res.warnings.append(f"{self.id}: multiple registerContentObserver calls in the "
                                f"manager class ({e}); left them unchanged. Setup may still hit "
                                "the permission screen.")
            return res
        if ospan is None:
            res.warnings.append(f"{self.id}: no VM-status observer registration found in the "
                                "manager class; if setup still shows the permission screen, the "
                                "app changed how it watches status.")
            return res
        new_mtext, removed = smali.remove_lines_in_method(mtext, ospan, "registerContentObserver")
        if removed:
            path.write_text(new_mtext, encoding="utf-8", errors="surrogatepass")
            res.changes.append(f"{path.name}: removed VM-status ContentObserver registration "
                               f"({removed} instruction)")
        else:
            res.warnings.append(f"{self.id}: found the observer method but no removable "
                                "registerContentObserver instruction line.")
        return res


CODE_PATCHES: list[CodePatch] = [UserInitiatedTerminalPatch()]


def code_patches_by_id() -> dict[str, CodePatch]:
    return {p.id: p for p in CODE_PATCHES}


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
    if opts.resources:
        # Resource rebuilds need aapt2; wire the SDK one in when a patch first needs res/.
        raise PatchError("resource-level code patches are not implemented yet; only smali "
                         "patches (resources=False) are supported")
    # Flags that work across apktool 2.4–3.0: short -f (force rebuild) and -o (output). The
    # 2.x spelling --force-all was removed in 3.0. A --no-res-decoded project copies its
    # resources on build without aapt2, so no resource flag is needed here.
    cmd = apktool + ["build", "-f", "-o", str(out_apk), str(project_dir)]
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
