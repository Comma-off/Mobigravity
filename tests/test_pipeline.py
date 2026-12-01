# SPDX-License-Identifier: LGPL-3.0-or-later
import json
import os
import zipfile
from pathlib import Path

import pytest

import fixtures
from mobigravity import apk, axml, cli, diagnostics, pipeline, signing
from mobigravity.errors import InputError, UnsupportedVersionError, ValidationError


def _opts(tmp_path, **kw):
    kw.setdefault("output_dir", tmp_path / "out")
    kw.setdefault("key_dir", tmp_path / "mg-key")
    kw.setdefault("keygen", True)
    kw.setdefault("versions", fixtures.FIXTURE_VERSIONS)
    return pipeline.Options(**kw)


def _manifest(path: Path) -> axml.Document:
    return axml.parse(zipfile.ZipFile(path).read("AndroidManifest.xml"))


def test_single_apk_end_to_end(tmp_path):
    src = fixtures.write_single_apk(tmp_path)
    before = src.read_bytes()
    r = pipeline.run(src, _opts(tmp_path), log=lambda m: None)

    assert src.read_bytes() == before, "input must never be modified"
    [out] = r.outputs
    doc = _manifest(out.path)
    root = doc.root
    assert root.get("package", ns=None) == "com.mobi.gravity"

    app = next(root.iter("application"))
    assert app.get("name") == f"{fixtures.PKG}.AntigravityApp"   # class names expanded, not renamed
    assert app.get("label") == "MobiGravity"
    acts = {a.get("name"): a for a in root.iter("activity")}
    assert f"{fixtures.PKG}.MainActivity" in acts
    assert f"{fixtures.PKG}.SettingsActivity" in acts               # no-dot form expanded
    assert acts[f"{fixtures.PKG}.MainActivity"].get("label") == "MobiGravity"
    assert acts[f"{fixtures.PKG}.SettingsActivity"].find_attr("screenOrientation") is None
    assert acts[f"{fixtures.PKG}.PortraitOnly"].get("screenOrientation") == 1

    q = next(root.iter("queries"))
    assert next(q.iter("provider")).get("authorities") == "com.android.virtualization.terminal.provider"
    auths = sorted(p.get("authorities") for p in next(root.iter("application")).iter("provider"))
    # fileprovider is hard-coded in the fixture's dex, so the default policy keeps it
    assert auths == ["com.google.android.apps.antigravity.fileprovider", "com.mobi.gravity.androidx-startup"]
    perm = "com.mobi.gravity.DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION"
    assert next(root.iter("permission")).get("name") == perm
    assert perm in [u.get("name") for u in root.iter("uses-permission")]
    assert next(root.iter("receiver")).get("permission") == perm
    assert next(root.iter("service")).get("process") == ":agent"
    meta = {m.get("name"): m.get("value") for m in root.iter("meta-data")}
    assert meta["com.mobi.gravity.ORIGINAL_PACKAGE"] == fixtures.PKG
    assert "package-identity" in meta["com.mobi.gravity.PATCHES"]

    z = zipfile.ZipFile(out.path)
    names = z.namelist()
    assert "META-INF/CERT.SF" not in names and "META-INF/MANIFEST.MF" not in names
    assert "META-INF/services/java.nio.file.spi.FileSystemProvider" in names
    assert z.read("classes.dex") == zipfile.ZipFile(src).read("classes.dex")

    res = signing.verify(out.path.read_bytes())
    assert res.cert_sha256s == [r.signer_sha256]
    report = json.loads(r.report_path.read_text())
    assert report["output"]["package"] == "com.mobi.gravity"
    assert (r.report_path.parent / "REPORT.md").exists()
    assert "adb install base.apk" in r.install_path.read_text()
    # The hard-coded authority in the fixture's dex must produce a warning, not silence.
    assert any("hard-coded" in w for w in report["patches"]["package-identity"]["warnings"])


def test_rename_all_authorities(tmp_path):
    src = fixtures.write_single_apk(tmp_path)
    r = pipeline.run(src, _opts(tmp_path, authority_policy="rename-all"), log=lambda m: None)
    app = next(_manifest(r.outputs[0].path).root.iter("application"))
    auths = sorted(p.get("authorities") for p in app.iter("provider"))
    assert auths == ["com.mobi.gravity.androidx-startup", "com.mobi.gravity.fileprovider"]


def test_output_is_reproducible(tmp_path):
    src = fixtures.write_single_apk(tmp_path)
    r1 = pipeline.run(src, _opts(tmp_path), log=lambda m: None)
    r2 = pipeline.run(src, _opts(tmp_path, output_dir=tmp_path / "out2"), log=lambda m: None)
    # The v2 signature (RSA PKCS#1 v1.5) is deterministic, so whole files match.
    assert r1.outputs[0].sha256 == r2.outputs[0].sha256


def test_bundle_merged_into_one_apk(tmp_path):
    src = fixtures.write_bundle(tmp_path)
    r = pipeline.run(src, _opts(tmp_path), log=lambda m: None)
    [out] = r.outputs
    assert out.name == f"MobiGravity-{fixtures.VERSION}.apk"
    z = zipfile.ZipFile(out.path)
    assert "lib/arm64-v8a/libagent.so" in z.namelist()
    root = _manifest(out.path).root
    meta = {m.get("name") for m in root.iter("meta-data")}
    assert "com.android.vending.splits.required" not in meta
    assert "adb install MobiGravity-" in r.install_path.read_text()


def test_bundle_end_to_end(tmp_path):
    src = fixtures.write_bundle(tmp_path)
    r = pipeline.run(src, _opts(tmp_path, merge_splits=False), log=lambda m: None)
    names = sorted(o.name for o in r.outputs)
    assert names == ["base.apk", "split_config.arm64_v8a.apk", "split_config.xxhdpi.apk"]
    certs = {tuple(signing.verify(o.path.read_bytes()).cert_sha256s) for o in r.outputs}
    assert len(certs) == 1
    for o in r.outputs:
        assert _manifest(o.path).root.get("package", ns=None) == "com.mobi.gravity"
    assert _manifest(tmp_path / "out" / "split_config.xxhdpi.apk").root.get("split", ns=None) == "config.xxhdpi"
    assert "install-multiple" in r.install_path.read_text()


def test_base_without_required_splits_is_a_blocker(tmp_path):
    key = fixtures.upstream_key(tmp_path)
    data = fixtures.build_apk(fixtures.base_manifest(split_required=True),
                              {"classes.dex": (fixtures.make_dex(["x"]), zipfile.ZIP_DEFLATED)})
    p = tmp_path / "base.apk"
    p.write_bytes(signing.sign_v2(data, key))
    ids = {f.id for f in diagnostics.run(apk.load(p))}
    assert "missing-splits" in ids


def test_diagnostics_findings(tmp_path):
    src = fixtures.write_single_apk(tmp_path, foreign_authority=True)
    f = {x.id: x for x in diagnostics.run(apk.load(src))}
    assert f["perm-manage-terminal"].severity == "blocker"
    assert f["lib-com.google.android.googlebook.framework"].severity == "blocker"
    assert "auth-com.google.android.gms.auth.api.signin" in f
    assert "terminal-code" in f
    assert "authority-com.example.shared" in f
    assert f"orientation-{fixtures.PKG}.SettingsActivity" in f
    assert "perm-internet" not in f  # grantable, so not reported


def test_rejects_other_packages(tmp_path):
    doc = fixtures.base_manifest()
    doc.root.set_string("package", "com.example.other", ns=None)
    p = tmp_path / "other.apk"
    p.write_bytes(signing.sign_v2(fixtures.build_apk(doc), fixtures.upstream_key(tmp_path)))
    with pytest.raises(ValidationError, match="not Antigravity"):
        pipeline.run(p, _opts(tmp_path), log=lambda m: None)


def test_rejects_already_patched(tmp_path):
    src = fixtures.write_single_apk(tmp_path)
    r = pipeline.run(src, _opts(tmp_path), log=lambda m: None)
    with pytest.raises(ValidationError, match="already been patched"):
        pipeline.run(r.outputs[0].path, _opts(tmp_path, output_dir=tmp_path / "again"), log=lambda m: None)


def test_untested_version_needs_flag(tmp_path):
    src = fixtures.write_single_apk(tmp_path)
    versions = dict(fixtures.FIXTURE_VERSIONS, versions=[])
    with pytest.raises(UnsupportedVersionError):
        pipeline.run(src, _opts(tmp_path, versions=versions), log=lambda m: None)
    r = pipeline.run(src, _opts(tmp_path, versions=versions, allow_untested=True), log=lambda m: None)
    assert r.outputs


def test_broken_version_refused_even_with_flag(tmp_path):
    src = fixtures.write_single_apk(tmp_path)
    versions = dict(fixtures.FIXTURE_VERSIONS,
                    versions=[{"version_name": fixtures.VERSION, "status": "broken", "notes": "x"}])
    with pytest.raises(UnsupportedVersionError):
        pipeline.run(src, _opts(tmp_path, versions=versions, allow_untested=True), log=lambda m: None)


def test_tampered_input_refused(tmp_path):
    src = fixtures.write_single_apk(tmp_path)
    data = bytearray(src.read_bytes())
    off = data.find(b"hello")  # inside the stored dex? may be compressed; flip a byte in entries
    data[64] ^= 0x01
    bad = tmp_path / "bad" / "antigravity.apk"
    bad.parent.mkdir()
    bad.write_bytes(bytes(data))
    with pytest.raises((ValidationError, InputError)):
        pipeline.run(bad, _opts(tmp_path), log=lambda m: None)


def test_unsigned_input_refused(tmp_path):
    p = tmp_path / "u.apk"
    p.write_bytes(fixtures.build_apk(fixtures.base_manifest()))
    with pytest.raises(ValidationError, match="no v2/v3 signature"):
        pipeline.run(p, _opts(tmp_path), log=lambda m: None)


def test_not_an_apk(tmp_path):
    p = tmp_path / "x.apk"
    p.write_bytes(b"hello")
    with pytest.raises(InputError):
        apk.load(p)


def test_output_dir_guards(tmp_path):
    src = fixtures.write_single_apk(tmp_path)
    with pytest.raises(InputError):
        pipeline.run(src, _opts(tmp_path, output_dir=tmp_path), log=lambda m: None)
    (tmp_path / "busy").mkdir()
    (tmp_path / "busy" / "f").write_text("x")
    with pytest.raises(InputError, match="not empty"):
        pipeline.run(src, _opts(tmp_path, output_dir=tmp_path / "busy"), log=lambda m: None)


def test_required_patch_cannot_be_excluded(tmp_path):
    from mobigravity.errors import PatchError
    src = fixtures.write_single_apk(tmp_path)
    with pytest.raises(PatchError):
        pipeline.run(src, _opts(tmp_path, exclude=["package-identity"]), log=lambda m: None)


def test_opt_in_shared_library_patch(tmp_path):
    src = fixtures.write_single_apk(tmp_path)
    r = pipeline.run(src, _opts(tmp_path, include=["optional-shared-libraries"]), log=lambda m: None)
    lib = next(_manifest(r.outputs[0].path).root.iter("uses-library"))
    assert lib.get("required") is False


def test_cli_patch_and_errors(tmp_path, capsys, monkeypatch):
    src = fixtures.write_single_apk(tmp_path)
    monkeypatch.setattr(pipeline, "supported_versions", lambda: fixtures.FIXTURE_VERSIONS)
    rc = cli.main(["patch", str(src), "-o", str(tmp_path / "o"), "--keygen",
                   "--key-dir", str(tmp_path / "k")])
    assert rc == 0
    assert (tmp_path / "o" / "base.apk").exists()
    rc = cli.main(["patch", str(tmp_path / "missing.apk"), "-o", str(tmp_path / "o2")])
    assert rc == 2
    assert "input file not found" in capsys.readouterr().err


REAL_APK = os.environ.get("MOBIGRAVITY_REAL_APK")


@pytest.mark.skipif(not REAL_APK, reason="set MOBIGRAVITY_REAL_APK to an aapt2-built APK")
def test_real_apk_through_pipeline(tmp_path):
    """Runs a real, AGP-built APK (not Antigravity) through every stage, with the expected
    package overridden. Proves the container, manifest and signing handling on real files."""
    pkg = apk.load(REAL_APK)
    name = pkg.base.info.package
    versions = {"versions": [{"version_name": pkg.base.info.version_name, "status": "supported"}],
                "known_signer_cert_sha256": []}
    r = pipeline.run(REAL_APK, _opts(tmp_path, expected_package=name, versions=versions),
                     log=lambda m: None)
    out = r.outputs[0].path
    assert _manifest(out).root.get("package", ns=None) == "com.mobi.gravity"
    src_z, out_z = zipfile.ZipFile(REAL_APK), zipfile.ZipFile(out)
    for n in src_z.namelist():
        if n == "AndroidManifest.xml" or n.startswith("META-INF/") and n.split("/")[-1].upper().endswith((".SF", ".RSA", ".MF")):
            continue
        assert src_z.read(n) == out_z.read(n), n
    pytest.importorskip("androguard")
    from androguard.core.apk import APK
    a = APK(str(out))
    assert a.get_package() == "com.mobi.gravity"
    assert a.is_signed_v2()


def test_hostile_split_name_cannot_escape_output_dir(tmp_path):
    a = apk.ApkFile("x", b"", fixtures.split_manifest("../../evil"),
                    __import__("mobigravity.manifest", fromlist=["x"]).ManifestInfo.from_document(
                        fixtures.split_manifest("../../evil")))
    name = pipeline._out_name(a)
    assert "/" not in name and "\\" not in name and Path(name).name == name
    assert name.startswith("split_") and name.endswith(".apk")


def test_apk_without_activities_is_flagged(tmp_path):
    doc = fixtures.base_manifest()
    app = next(doc.root.iter("application"))
    app.children = [c for c in app.children if getattr(c, "name", "") not in ("activity",)]
    p = tmp_path / "stub.apk"
    p.write_bytes(signing.sign_v2(fixtures.build_apk(doc), fixtures.upstream_key(tmp_path)))
    f = {x.id: x for x in diagnostics.run(apk.load(p))}
    assert f["no-ui"].severity == "blocker"


def test_placeholder_1_0_is_refused_by_default_policy(tmp_path):
    versions = pipeline.supported_versions()
    entry = next(v for v in versions["versions"] if v["version_name"] == "1.0")
    assert entry["status"] == "broken"


def test_arsc_merge_keeps_every_entry():
    from mobigravity import arsc
    base = fixtures.make_arsc({b"\0\0\0\0": {0: "Antigravity", 1: "Hello"}}, fixtures.ARSC_KEYS)
    split = fixtures.make_arsc({b"et\0\0": {1: "Tere", 2: "Ainult"}}, fixtures.ARSC_KEYS,
                               styled={"Tere": [(0, 0, 3)]})
    assert arsc.serialize(arsc.parse(base)) == base
    merged = arsc.merge(base, [split])
    assert arsc.verify_merge(base, [split], merged) == 4
    t = arsc.parse(merged)
    assert t.strings.strings[0] == "Tere" and len(t.strings.styles) == 1  # styled first


def test_arsc_merge_with_androguard():
    pytest.importorskip("androguard")
    from loguru import logger
    logger.remove()
    from androguard.core.axml import ARSCParser
    from mobigravity import arsc
    base = fixtures.make_arsc({b"\0\0\0\0": {0: "Antigravity", 1: "Hello"}}, fixtures.ARSC_KEYS)
    split = fixtures.make_arsc({b"et\0\0": {1: "Tere", 2: "Ainult"}}, fixtures.ARSC_KEYS)
    p = ARSCParser(arsc.merge(base, [split]))
    vals = {(c.get_language(), v) for c, v in p.get_resolved_res_configs(0x7F010001)}
    assert ("et", "Tere") in vals and ("\x00\x00", "Hello") in vals
