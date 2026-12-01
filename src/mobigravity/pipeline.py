# SPDX-License-Identifier: LGPL-3.0-or-later
"""The patching pipeline: acquire → validate → inspect → patch → rebuild → sign → verify → output."""

from __future__ import annotations

import hashlib
import io
import json
import re
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Callable

from . import __version__, apk as apkmod, axml, diagnostics, dex, signing, splitmerge, zipbuild
from .errors import (InputError, PatchError, SigningError, UnsupportedVersionError,
                     ValidationError)
from .patches import PatchContext, WorkingApk, select

ANTIGRAVITY_PACKAGE = "com.google.android.apps.antigravity"
MOBIGRAVITY_PACKAGE = "com.mobi.gravity"
APP_LABEL = "MobiGravity"


def supported_versions() -> dict:
    return json.loads(resources.files("mobigravity").joinpath("data/supported_versions.json").read_text())


@dataclass
class Options:
    output_dir: Path
    include: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)
    allow_untested: bool = False
    key_dir: Path | None = None
    keygen: bool = False
    signer: str = "builtin"                 # "builtin" or "apksigner"
    force: bool = False
    expected_package: str = ANTIGRAVITY_PACKAGE
    new_package: str = MOBIGRAVITY_PACKAGE
    app_label: str = APP_LABEL
    authority_policy: str = "keep-hardcoded"   # or "rename-all"
    merge_splits: bool = True                  # one universal APK instead of a split set
    versions: dict | None = None            # override for tests


@dataclass
class OutputApk:
    name: str
    path: Path
    sha256: str
    split: str | None


@dataclass
class Result:
    input: apkmod.InputPackage
    findings: list[diagnostics.Finding]
    patch_log: dict[str, dict[str, list[str]]]
    outputs: list[OutputApk]
    signer_sha256: str
    report_path: Path
    install_path: Path


Log = Callable[[str], None]


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def validate(pkg: apkmod.InputPackage, opts: Options, log: Log = lambda m: None) -> dict:
    """Check identity, version and signatures of the input. Returns facts for the report."""
    base = pkg.base.info
    if base.package != opts.expected_package:
        if base.package == opts.new_package:
            raise ValidationError("this APK has already been patched by MobiGravity",
                                  hint="Start from the original Antigravity APK.")
        raise ValidationError(
            f"this is {base.package}, not Antigravity ({opts.expected_package})",
            hint="MobiGravity only patches Google's Antigravity app for Googlebook.")

    versions = opts.versions or supported_versions()
    entry = next((v for v in versions["versions"] if v["version_name"] == base.version_name), None)
    status = entry["status"] if entry else "unknown"
    log(f"version {base.version_name} (code {base.version_code}): {status}")
    if status == "broken":
        raise UnsupportedVersionError(
            f"Antigravity {base.version_name} is known not to work with this MobiGravity release",
            hint=entry.get("notes"))
    if status != "supported" and not opts.allow_untested:
        raise UnsupportedVersionError(
            f"Antigravity {base.version_name} has not been tested with MobiGravity {__version__} "
            f"(status: {status})",
            hint="Re-run with --allow-untested to patch it anyway, and please report the result.")

    if opts.signer == "builtin" and (base.min_sdk is None or base.min_sdk < 24):
        raise ValidationError(
            f"minSdkVersion is {base.min_sdk}; the built-in v2 signer needs 24 or higher",
            hint="Use --signer apksigner (Android SDK build-tools) to add a v1 signature.")

    certs: set[str] = set()
    for a in pkg.apks:
        try:
            res = signing.verify(a.data)
        except SigningError as e:
            raise ValidationError(f"{a.name}: signature check failed: {e}",
                                  hint="The file was altered or damaged. Obtain a fresh copy.") from None
        if not res.signed:
            raise ValidationError(f"{a.name} has no v2/v3 signature",
                                  hint="Only Play-distributed, signed APKs are accepted as input.")
        certs.update(res.cert_sha256s[:1])
    if len(certs) != 1:
        raise ValidationError("the APKs in this bundle are signed by different certificates")
    cert = next(iter(certs))
    known = versions.get("known_signer_cert_sha256", [])
    if known and cert not in known:
        raise ValidationError(f"unexpected signing certificate {cert}",
                              hint="This does not look like Google's build of Antigravity.")
    log(f"input signer certificate sha256: {cert}" + ("" if known else " (not pinned yet)"))
    return {"version_status": status, "input_signer_sha256": cert, "signer_pinned": bool(known)}


# ---------------------------------------------------------------------------
# Output verification
# ---------------------------------------------------------------------------

def verify_output(apks: dict[str, bytes], key_sha256: str, opts: Options,
                  min_sdk: int | None = None) -> None:
    codes = set()
    for name, data in apks.items():
        res = signing.verify(data)
        if not res.v2 or res.cert_sha256s != [key_sha256]:
            raise SigningError(f"{name}: output is not signed with the MobiGravity key")
        bad = zipbuild.misaligned_entries(data)
        if bad:
            raise SigningError(f"{name}: misaligned entries: {', '.join(bad[:5])}")
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if z.testzip() is not None:
                raise SigningError(f"{name}: output ZIP is corrupt")
            doc = axml.parse(z.read("AndroidManifest.xml"))
        root = doc.root
        if root.get("package", ns=None) != opts.new_package:
            raise PatchError(f"{name}: output package is not {opts.new_package}")
        if opts.authority_policy == "rename-all":
            app = next(root.iter("application"), None)
            for p in (app.iter("provider") if app is not None else []):
                for auth in str(p.get("authorities") or "").split(";"):
                    if auth.startswith(opts.expected_package + "."):
                        raise PatchError(f"{name}: provider authority {auth} was not renamed")
        codes.add(root.get("versionCode"))
    if len(codes) != 1:
        raise PatchError("output APKs have different versionCodes")

    tool = signing.find_apksigner()
    if tool:
        with tempfile.TemporaryDirectory() as td:
            for name, data in apks.items():
                p = Path(td) / "check.apk"
                p.write_bytes(data)
                # Config splits usually omit <uses-sdk>; apksigner would then assume API 1 and
                # demand a v1 signature. The base APK's minSdk applies to the whole set.
                cmd = [tool, "verify"]
                if min_sdk:
                    cmd += ["--min-sdk-version", str(min_sdk)]
                r = subprocess.run(cmd + [str(p)], capture_output=True, text=True)
                if r.returncode != 0:
                    raise SigningError(f"{name}: apksigner verify failed: {r.stderr.strip()}")


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------

def _out_name(a: apkmod.ApkFile) -> str:
    if a.is_base:
        return "base.apk"
    # The split name comes from untrusted input; keep it to a safe file-name alphabet.
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", a.info.split or "unnamed").lstrip(".") or "unnamed"
    return f"split_{safe[:100]}.apk"


def run(input_path: str | Path, opts: Options, log: Log = print) -> Result:
    # 1. Acquire
    src = Path(input_path).expanduser().resolve()
    out_dir = opts.output_dir.expanduser().resolve()
    if src.parent == out_dir:
        raise InputError("the output directory must not be the directory holding the input file",
                         hint="The original APK is never modified or overwritten; choose another -o.")
    if out_dir.exists() and any(out_dir.iterdir()) and not opts.force:
        raise InputError(f"output directory {out_dir} is not empty",
                         hint="Choose an empty directory or pass --force to overwrite.")
    log(f"[1/9] loading {src}")
    pkg = apkmod.load(src)
    log(f"      {pkg.kind}: {', '.join(a.name for a in pkg.apks)}")

    # 2. Validate
    log("[2/9] validating identity, version and signatures")
    facts = validate(pkg, opts, log=lambda m: log("      " + m))

    # 3. Inspect / diagnose
    log("[3/9] running compatibility diagnostics")
    findings = diagnostics.run(pkg)
    s = diagnostics.summarize(findings)
    log(f"      {s['blockers']} blocker(s), {s['warnings']} warning(s), {s['info']} info")

    # 4. Prepare working copies (bytes in memory; the input file is not touched again)
    log("[4/9] extracting")
    work: list[WorkingApk] = []
    for a in pkg.apks:
        work.append(WorkingApk(a.name, a.is_base, axml.parse(a.zip().read("AndroidManifest.xml")),
                               zipbuild.entries_from(a.zip())))

    # 5. Patch
    chosen = select(opts.include, opts.exclude)
    log(f"[5/9] applying patches: {', '.join(p.id for p in chosen)}")
    ctx = PatchContext(original_package=opts.expected_package, new_package=opts.new_package,
                       app_label=opts.app_label, patcher_version=__version__,
                       dex_strings=dex.StringTable(pkg.base.zip()).all(),
                       options={"applied_patch_ids": [p.id for p in chosen],
                                "authority_policy": opts.authority_policy})
    patch_log: dict[str, dict[str, list[str]]] = {}
    for p in chosen:
        entry = patch_log.setdefault(p.id, {"changes": [], "warnings": []})
        for w in work:
            if p.base_only and not w.is_base:
                continue
            try:
                r = p.apply(ctx, w)
            except PatchError:
                raise
            except Exception as e:  # turn unexpected failures into a clear message
                raise PatchError(f"patch '{p.id}' failed on {w.name}: {e}") from e
            entry["changes"] += [f"{w.name}: {c}" for c in r.changes]
            entry["warnings"] += [f"{w.name}: {c}" for c in r.warnings]
        for wmsg in entry["warnings"]:
            log(f"      warning [{p.id}] {wmsg}")

    # 6. Rebuild
    # (name, working apk, split name) for every APK to write
    targets = [(_out_name(a), w, a.info.split) for w, a in zip(work, pkg.apks)]
    if opts.merge_splits and pkg.splits:
        log("      merging splits into one universal APK")
        bw = next(w for w in work if w.is_base)
        merged, mlog = splitmerge.merge(bw, [w for w in work if not w.is_base])
        patch_log["merge-splits"] = {"changes": mlog, "warnings": []}
        for m in mlog:
            log(f"      {m}")
        vn = re.sub(r"[^A-Za-z0-9._-]", "_", pkg.base.info.version_name or "unknown")
        targets = [(f"MobiGravity-{vn}.apk", merged, None)]

    log("[6/9] rebuilding APKs")
    unsigned: dict[str, bytes] = {}
    for name, w, _split in targets:
        for e in w.entries:
            if e.name == "AndroidManifest.xml":
                e.data = axml.serialize(w.manifest)
        unsigned[name] = zipbuild.build(w.entries)

    # 7. Sign
    key_dir = opts.key_dir or signing.default_key_dir()
    if opts.keygen and not (key_dir / signing.KEY_FILE).exists():
        log(f"[7/9] generating a new signing key in {key_dir}")
        key = signing.generate_key(key_dir)
    else:
        log(f"[7/9] signing with key from {key_dir}")
        key = signing.load_key(key_dir)
    signed: dict[str, bytes] = {}
    for name, data in unsigned.items():
        if opts.signer == "apksigner":
            signed[name] = signing.sign_with_apksigner(data, key, pkg.base.info.min_sdk)
        else:
            signed[name] = signing.sign_v2(data, key)

    # 8. Verify
    log("[8/9] verifying output")
    verify_output(signed, key.cert_sha256, opts, pkg.base.info.min_sdk)

    # 9. Write
    log(f"[9/9] writing to {out_dir}")
    out_dir.mkdir(parents=True, exist_ok=True)
    outputs = []
    for name, _w, split in targets:
        path = out_dir / name
        path.write_bytes(signed[name])
        outputs.append(OutputApk(name, path, hashlib.sha256(signed[name]).hexdigest(), split))

    result = Result(pkg, findings, patch_log, outputs, key.cert_sha256,
                    out_dir / "mobigravity-report.json", out_dir / "INSTALL.md")
    _write_report(result, facts, opts)
    _write_install(result)
    return result


def _write_report(r: Result, facts: dict, opts: Options) -> None:
    b = r.input.base.info
    data = {
        "mobigravity_version": __version__,
        "input": {"file": r.input.source.name, "sha256": r.input.source_sha256,
                  "package": b.package, "version_name": b.version_name,
                  "version_code": b.version_code, "apks": [a.name for a in r.input.apks], **facts},
        "output": {"package": opts.new_package, "signer_sha256": r.signer_sha256,
                   "apks": [{"file": o.name, "sha256": o.sha256, "split": o.split} for o in r.outputs]},
        "patches": r.patch_log,
        "diagnostics": {"summary": diagnostics.summarize(r.findings),
                        "findings": diagnostics.to_dicts(r.findings)},
    }
    r.report_path.write_text(json.dumps(data, indent=2) + "\n")
    md = [f"# MobiGravity report — Antigravity {b.version_name}", "",
          f"* Input: `{r.input.source.name}` (sha256 `{r.input.source_sha256}`)",
          f"* Output package: `{opts.new_package}`, signer sha256 `{r.signer_sha256}`",
          f"* Version status: **{facts['version_status']}**", "",
          "The output passed package-level verification (signature, alignment, manifest). That "
          "does not mean every feature works; see the diagnostics below.", "",
          "## Diagnostics", "", diagnostics.to_markdown(r.findings), "## Patches", ""]
    for pid, entry in r.patch_log.items():
        md.append(f"### {pid}")
        md += [f"* {c}" for c in entry["changes"]] or ["* (no changes)"]
        md += [f"* ⚠ {w}" for w in entry["warnings"]]
        md.append("")
    (r.report_path.parent / "REPORT.md").write_text("\n".join(md))


def _write_install(r: Result) -> None:
    files = " ".join(o.name for o in r.outputs)
    single = len(r.outputs) == 1
    text = f"""# Installing MobiGravity

From a computer with Android platform-tools, in this directory:

    adb {'install' if single else 'install-multiple'} {files}

{'' if single else 'All split APKs must be installed together in one command. '}On the device
itself you can also use any installer that supports {'APKs' if single else 'split APK sets (for example SAI)'}.

MobiGravity installs as `com.mobi.gravity` next to the original app. Updates must be signed
with the same key (sha256 `{r.signer_sha256}`); keep it backed up.
"""
    r.install_path.write_text(text)
