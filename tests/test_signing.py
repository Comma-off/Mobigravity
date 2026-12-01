# SPDX-License-Identifier: LGPL-3.0-or-later
import shutil
import subprocess
import zipfile

import pytest

import fixtures
from mobigravity import signing, zipbuild
from mobigravity.errors import SigningError


def _unsigned():
    return fixtures.build_apk(fixtures.base_manifest(), {
        "classes.dex": (fixtures.make_dex(["a"]), zipfile.ZIP_DEFLATED),
        "big.bin": (bytes(range(256)) * 9000, zipfile.ZIP_STORED),  # > 1 MiB: several chunks
    })


def test_sign_then_verify(tmp_path):
    key = signing.generate_key(tmp_path / "k")
    signed = signing.sign_v2(_unsigned(), key)
    res = signing.verify(signed)
    assert res.cert_sha256s == [key.cert_sha256]
    assert res.v2 and not res.v3


def test_tampering_is_detected(tmp_path):
    key = signing.generate_key(tmp_path / "k")
    signed = bytearray(signing.sign_v2(_unsigned(), key))
    signed[200] ^= 0xFF
    with pytest.raises(SigningError):
        signing.verify(bytes(signed))


def test_refuses_to_overwrite_key(tmp_path):
    signing.generate_key(tmp_path / "k")
    with pytest.raises(SigningError):
        signing.generate_key(tmp_path / "k")


def test_key_file_permissions(tmp_path):
    signing.generate_key(tmp_path / "k")
    mode = (tmp_path / "k" / signing.KEY_FILE).stat().st_mode & 0o777
    assert mode == 0o600


def test_alignment(tmp_path):
    apk = fixtures.build_apk(fixtures.base_manifest(), {
        "resources.arsc": (b"r" * 13, zipfile.ZIP_STORED),
        "lib/arm64-v8a/liba.so": (b"\x7fELF" * 10, zipfile.ZIP_STORED),
        "odd-name-x.bin": (b"q" * 7, zipfile.ZIP_STORED),
    })
    assert zipbuild.misaligned_entries(apk) == []


@pytest.mark.skipif(not shutil.which("apksigtool"), reason="apksigtool not installed")
def test_independent_verifier_accepts_our_signature(tmp_path):
    key = signing.generate_key(tmp_path / "k")
    p = tmp_path / "s.apk"
    p.write_bytes(signing.sign_v2(_unsigned(), key))
    r = subprocess.run(["apksigtool", "verify", str(p)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "v2 verified" in r.stdout


@pytest.mark.skipif(not signing.find_apksigner(), reason="Android SDK apksigner not installed")
def test_official_apksigner_accepts_our_signature(tmp_path):
    key = signing.generate_key(tmp_path / "k")
    p = tmp_path / "s.apk"
    p.write_bytes(signing.sign_v2(_unsigned(), key))
    r = subprocess.run([signing.find_apksigner(), "verify", "-v", str(p)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
