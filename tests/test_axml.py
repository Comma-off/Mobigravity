# SPDX-License-Identifier: LGPL-3.0-or-later
import os
import zipfile
from pathlib import Path

import pytest

import fixtures
from mobigravity import axml

REAL_APK = os.environ.get("MOBIGRAVITY_REAL_APK")


def test_roundtrip_fixture_is_stable():
    doc = fixtures.base_manifest()
    data = axml.serialize(doc)
    again = axml.serialize(axml.parse(data))
    assert data == again
    assert axml.to_text(axml.parse(data)) == axml.to_text(doc)


def test_utf16_pool_roundtrip():
    doc = fixtures.base_manifest()
    doc.utf8 = False
    data = axml.serialize(doc)
    parsed = axml.parse(data)
    assert not parsed.utf8
    assert parsed.root.get("package", ns=None) == fixtures.PKG


def test_non_ascii_strings():
    doc = fixtures.base_manifest()
    app = next(doc.root.iter("application"))
    app.set_string("label", "Grävity ✦ 重力")
    parsed = axml.parse(axml.serialize(doc))
    assert next(parsed.root.iter("application")).get("label") == "Grävity ✦ 重力"


def test_new_attribute_is_sorted_by_resource_id():
    doc = fixtures.base_manifest()
    act = [e for e in doc.root.iter("activity")][0]
    act.remove_attr("label")
    act.set_string("label", "X")
    ids = [a.res_id for a in act.attributes if a.res_id is not None]
    assert ids == sorted(ids)


def test_androguard_reads_our_output():
    pytest.importorskip("androguard")
    from androguard.core.axml import AXMLPrinter
    data = axml.serialize(fixtures.base_manifest())
    xml = AXMLPrinter(data).get_xml_obj()
    assert xml.get("package") == fixtures.PKG
    names = [e.get("{http://schemas.android.com/apk/res/android}name") for e in xml.iter("activity")]
    assert ".MainActivity" in names


def test_rejects_plain_text_xml():
    with pytest.raises(axml.AxmlError):
        axml.parse(b"<?xml version='1.0'?><manifest/>")


@pytest.mark.skipif(not REAL_APK, reason="set MOBIGRAVITY_REAL_APK to an aapt2-built APK")
def test_real_manifest_semantic_roundtrip():
    raw = zipfile.ZipFile(REAL_APK).read("AndroidManifest.xml")
    doc = axml.parse(raw)
    out = axml.serialize(doc)
    assert axml.to_text(axml.parse(out)) == axml.to_text(doc)
    pytest.importorskip("androguard")
    from androguard.core.axml import AXMLPrinter
    a = AXMLPrinter(raw).get_xml()
    b = AXMLPrinter(out).get_xml()
    assert a == b
