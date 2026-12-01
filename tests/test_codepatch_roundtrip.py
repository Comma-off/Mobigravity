# SPDX-License-Identifier: LGPL-3.0-or-later
"""Integration test for the code-patch toolchain: decode -> rebuild -> sign -> verify.

Runs only where apktool is installed (CI, or a dev machine) and an APK is provided. It makes
no code change; it proves the round-trip itself is sound before any real smali patch relies
on it. The input is a public, Apache-2.0 app (Appium Settings), not Antigravity.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from mobigravity import codepatch, signing, zipbuild

REAL_APK = os.environ.get("MOBIGRAVITY_REAL_APK")
pytestmark = pytest.mark.skipif(
    not shutil.which("apktool") or not REAL_APK,
    reason="needs apktool on PATH and MOBIGRAVITY_REAL_APK")


def test_decode_rebuild_sign_verify(tmp_path):
    apk = Path(REAL_APK).read_bytes()
    opts = codepatch.DecodeOptions(resources=False)
    proj = tmp_path / "proj"
    (tmp_path / "in.apk").write_bytes(apk)
    codepatch.decode(tmp_path / "in.apk", proj, opts)
    assert (proj / "smali").is_dir()

    out = tmp_path / "out.apk"
    codepatch.build(proj, out, opts)
    rebuilt = out.read_bytes()

    # Realign and sign the rebuilt APK through the normal path.
    import io
    import zipfile
    with zipfile.ZipFile(io.BytesIO(rebuilt)) as z:
        entries = zipbuild.entries_from(z)
    aligned = zipbuild.build(entries)
    key = signing.generate_key(tmp_path / "k")
    signed = signing.sign_v2(aligned, key)
    assert zipbuild.misaligned_entries(signed) == []
    assert signing.verify(signed).cert_sha256s == [key.cert_sha256]

    tool = signing.find_apksigner()
    if tool:
        p = tmp_path / "signed.apk"
        p.write_bytes(signed)
        r = subprocess.run([tool, "verify", "--min-sdk-version", "26", str(p)],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr + r.stdout
