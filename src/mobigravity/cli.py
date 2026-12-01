# SPDX-License-Identifier: LGPL-3.0-or-later
"""Command-line interface: `mobigravity <command>`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__, apk, axml, diagnostics, patches, pipeline, signing
from .errors import MobiGravityError


def _cmd_inspect(a) -> int:
    pkg = apk.load(a.input)
    b = pkg.base.info
    print(f"file:        {pkg.source.name} ({pkg.kind}, sha256 {pkg.source_sha256})")
    print(f"package:     {b.package}")
    print(f"version:     {b.version_name} (code {b.version_code})")
    print(f"sdk:         min {b.min_sdk}, target {b.target_sdk}")
    print(f"apks:        {', '.join(x.name + (' [' + x.info.split + ']' if x.info.split else '') for x in pkg.apks)}")
    print(f"components:  {len(b.components)} ({sum(c.is_launcher for c in b.components)} launcher)")
    print(f"permissions: {len(b.uses_permissions)} requested, {len(b.declared_permissions)} declared")
    try:
        res = signing.verify(pkg.base.data)
        print(f"signature:   v2={bool(res.v2)} v3={bool(res.v3)} cert sha256 {', '.join(res.cert_sha256s) or '-'}")
    except MobiGravityError as e:
        print(f"signature:   INVALID ({e})")
    if a.manifest:
        print()
        print(axml.to_text(pkg.base.manifest_doc), end="")
    return 0


def _cmd_diagnose(a) -> int:
    pkg = apk.load(a.input)
    findings = diagnostics.run(pkg)
    if a.json:
        print(json.dumps({"summary": diagnostics.summarize(findings),
                          "findings": diagnostics.to_dicts(findings)}, indent=2))
    else:
        for f in findings:
            print(f"[{f.severity:7}] {f.area:11} {f.title}")
            print(f"            {f.detail}")
            print(f"            → {f.status}")
            for e in f.evidence[:3]:
                print(f"              · {e}")
        s = diagnostics.summarize(findings)
        print(f"\n{s['blockers']} blocker(s), {s['warnings']} warning(s), {s['info']} info")
    return 0


def _cmd_list_patches(a) -> int:
    for p in patches.ALL_PATCHES:
        flag = "required" if p.required else ("default" if p.default_enabled else "opt-in")
        print(f"{p.id:28} [{flag}] {p.title}")
        if a.verbose:
            print(f"    {p.description}\n")
    return 0


def _cmd_keygen(a) -> int:
    d = Path(a.key_dir) if a.key_dir else signing.default_key_dir()
    k = signing.generate_key(d)
    print(f"created signing key in {d}")
    print(f"certificate sha256: {k.cert_sha256}")
    print("Back up this directory. Every MobiGravity update must be signed with the same key.")
    return 0


def _cmd_verify(a) -> int:
    data = Path(a.apk).read_bytes()
    res = signing.verify(data)
    if not res.signed:
        print("not signed with APK Signature Scheme v2/v3")
        return 1
    print(f"v2 signers: {len(res.v2)}, v3 signers: {len(res.v3)}")
    for c in res.cert_sha256s:
        print(f"certificate sha256: {c}")
    return 0


def _cmd_patch(a) -> int:
    opts = pipeline.Options(
        output_dir=Path(a.output), include=a.include or [], exclude=a.exclude or [],
        allow_untested=a.allow_untested, key_dir=Path(a.key_dir) if a.key_dir else None,
        keygen=a.keygen, signer=a.signer, force=a.force,
        authority_policy="rename-all" if a.rename_all_authorities else "keep-hardcoded",
        merge_splits=not a.keep_splits)
    r = pipeline.run(a.input, opts, log=print)
    s = diagnostics.summarize(r.findings)
    print()
    print(f"Done. {len(r.outputs)} APK(s) written to {r.report_path.parent}")
    print(f"Report: {r.report_path.parent / 'REPORT.md'}   Install: {r.install_path}")
    if s["blockers"]:
        print(f"Note: diagnostics found {s['blockers']} blocker(s). The output passed MobiGravity's "
              "package checks, but blockers can stop installation or features; see REPORT.md.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="mobigravity", description=__doc__)
    p.add_argument("--version", action="version", version=f"mobigravity {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("inspect", help="show package metadata")
    s.add_argument("input")
    s.add_argument("--manifest", action="store_true", help="also print the decoded manifest")
    s.set_defaults(func=_cmd_inspect)

    s = sub.add_parser("diagnose", help="compatibility report for standard Android")
    s.add_argument("input")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=_cmd_diagnose)

    s = sub.add_parser("list-patches", help="list available patches")
    s.add_argument("-v", "--verbose", action="store_true")
    s.set_defaults(func=_cmd_list_patches)

    s = sub.add_parser("keygen", help="create the local MobiGravity signing key")
    s.add_argument("--key-dir")
    s.set_defaults(func=_cmd_keygen)

    s = sub.add_parser("verify", help="verify an APK's v2/v3 signature")
    s.add_argument("apk")
    s.set_defaults(func=_cmd_verify)

    s = sub.add_parser("patch", help="build an installable MobiGravity APK")
    s.add_argument("input", help="Antigravity .apk or split bundle (.apks/.xapk/.apkm/.zip)")
    s.add_argument("-o", "--output", required=True, help="empty output directory")
    s.add_argument("--include", action="append", metavar="PATCH", help="enable an opt-in patch")
    s.add_argument("--exclude", action="append", metavar="PATCH", help="disable a default patch")
    s.add_argument("--allow-untested", action="store_true",
                   help="patch versions not marked supported")
    s.add_argument("--key-dir", help="signing key directory (default: user config dir)")
    s.add_argument("--keygen", action="store_true", help="create a signing key if none exists")
    s.add_argument("--signer", choices=["builtin", "apksigner"], default="builtin")
    s.add_argument("--force", action="store_true", help="overwrite a non-empty output directory")
    s.add_argument("--keep-splits", action="store_true",
                   help="write the split APK set instead of merging it into one universal APK")
    s.add_argument("--rename-all-authorities", action="store_true",
                   help="also rename provider authorities the app's code hard-codes (allows "
                        "installing next to the original, but breaks the features using them)")
    s.set_defaults(func=_cmd_patch)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except MobiGravityError as e:
        print(f"error: {e}", file=sys.stderr)
        if e.hint:
            print(f"hint: {e.hint}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
