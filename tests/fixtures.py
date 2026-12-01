# SPDX-License-Identifier: LGPL-3.0-or-later
"""Synthetic stand-ins for the Antigravity APK.

The real APK is proprietary and is never committed. These fixtures reproduce the
*structures* the patcher has to handle (relative class names, providers, app-defined
permissions, a split set, stored native libraries, dex string tables) so the whole pipeline
can be tested end to end. They are not copies of anything in Google's app; the permission
named MANAGE_TERMINAL here uses a made-up prefix because the real one is not public.
"""

from __future__ import annotations

import struct
import zipfile
from pathlib import Path

from mobigravity import axml, signing, zipbuild
from mobigravity.axml import (ANDROID_NS, TYPE_INT_BOOLEAN, TYPE_INT_DEC, TYPE_INT_HEX, TYPE_REFERENCE,
                              TYPE_STRING, Attribute, Document, Element, Namespace)

PKG = "com.google.android.apps.antigravity"
VERSION = "0.0.0-fixture"

# Framework attribute resource ids (public.xml).
IDS = {"label": 0x01010001, "icon": 0x01010002, "name": 0x01010003, "permission": 0x01010006,
       "exported": 0x01010010, "process": 0x01010011, "taskAffinity": 0x01010012,
       "authorities": 0x01010018, "screenOrientation": 0x0101001E, "value": 0x01010024,
       "protectionLevel": 0x01010009, "versionCode": 0x0101021B, "versionName": 0x0101021C,
       "minSdkVersion": 0x0101020C, "targetSdkVersion": 0x01010270, "required": 0x0101028E}


def s(name, value):
    return Attribute(ANDROID_NS, name, IDS[name], TYPE_STRING, 0, string=value, raw=value)


def i(name, value, t=TYPE_INT_DEC):
    return Attribute(ANDROID_NS, name, IDS[name], t, value)


def b(name, value):
    return Attribute(ANDROID_NS, name, IDS[name], TYPE_INT_BOOLEAN, 0xFFFFFFFF if value else 0)


def ref(name, rid):
    return Attribute(ANDROID_NS, name, IDS[name], TYPE_REFERENCE, rid)


def el(name, attrs=(), children=()):
    e = Element(None, name, list(attrs), list(children))
    e._sort_attributes()
    return e


def launcher_filter():
    return el("intent-filter", [], [el("action", [s("name", "android.intent.action.MAIN")]),
                                    el("category", [s("name", "android.intent.category.LAUNCHER")])])


def base_manifest(split_required: bool = False, foreign_authority: bool = False) -> Document:
    perm = f"{PKG}.DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION"
    providers = [
        el("provider", [s("name", "androidx.core.content.FileProvider"),
                        s("authorities", f"{PKG}.fileprovider"), b("exported", False)]),
        el("provider", [s("name", "androidx.startup.InitializationProvider"),
                        s("authorities", f"{PKG}.androidx-startup"), b("exported", False)]),
    ]
    if foreign_authority:
        providers.append(el("provider", [s("name", ".SharedProvider"),
                                         s("authorities", "com.example.shared")]))
    app = el("application", [s("name", ".AntigravityApp"), ref("label", 0x7F120001),
                             ref("icon", 0x7F0E0000)], [
        el("activity", [s("name", ".MainActivity"), ref("label", 0x7F120001), b("exported", True)],
           [launcher_filter()]),
        el("activity", [s("name", "SettingsActivity"), i("screenOrientation", 0)]),
        el("activity", [s("name", ".PortraitOnly"), i("screenOrientation", 1)]),
        el("service", [s("name", ".agent.AgentService"), s("process", ":agent")]),
        el("receiver", [s("name", ".BootReceiver"), s("permission", perm)]),
        *providers,
        el("uses-library", [s("name", "com.google.android.googlebook.framework"), b("required", True)]),
        el("meta-data", [s("name", "com.android.vending.splits.required"), b("value", split_required)]),
    ])
    root_attrs = [i("versionCode", 1), s("versionName", VERSION),
                  Attribute(None, "package", None, TYPE_STRING, 0, string=PKG, raw=PKG)]
    root = el("manifest", root_attrs, [
        el("uses-sdk", [i("minSdkVersion", 34), i("targetSdkVersion", 36)]),
        el("permission", [s("name", perm), i("protectionLevel", 2, TYPE_INT_HEX)]),
        el("uses-permission", [s("name", perm)]),
        el("uses-permission", [s("name", "android.permission.INTERNET")]),
        el("uses-permission", [s("name", "android.permission.POST_NOTIFICATIONS")]),
        el("uses-permission", [s("name", "com.example.fixture.permission.MANAGE_TERMINAL")]),
        el("uses-feature", [s("name", "android.hardware.type.pc"), b("required", True)]),
        el("queries", [], [el("provider", [s("authorities", "com.android.virtualization.terminal.provider")])]),
        app,
    ])
    return Document([Namespace("android", ANDROID_NS)], root)



def split_manifest(split: str) -> Document:
    root = el("manifest", [i("versionCode", 1), s("versionName", VERSION),
                           Attribute(None, "package", None, TYPE_STRING, 0, string=PKG, raw=PKG),
                           Attribute(None, "split", None, TYPE_STRING, 0, string=split, raw=split)],
              [el("application", [b("exported", False)])])
    return Document([Namespace("android", ANDROID_NS)], root)


def make_dex(strings: list[str]) -> bytes:
    """A structurally minimal .dex with only a string table (enough for MobiGravity's reader)."""
    strings = sorted(strings)
    header = bytearray(0x70)
    header[0:8] = b"dex\n035\x00"
    ids_off = 0x70
    data = bytearray()
    data_off = ids_off + 4 * len(strings)
    offs = []
    for st in strings:
        offs.append(data_off + len(data))
        enc = st.encode("utf-8")
        n = len(st)
        while True:  # uleb128
            byte = n & 0x7F
            n >>= 7
            data.append(byte | (0x80 if n else 0))
            if not n:
                break
        data += enc + b"\x00"
    struct.pack_into("<I", header, 0x20, 0x70 + 4 * len(strings) + len(data))  # file_size
    struct.pack_into("<I", header, 0x24, 0x70)                                  # header_size
    struct.pack_into("<I", header, 0x28, 0x12345678)                            # endian tag
    struct.pack_into("<II", header, 0x38, len(strings), ids_off)
    return bytes(header) + struct.pack(f"<{len(strings)}I", *offs) + bytes(data)


DEX_STRINGS = [
    "Lcom/google/android/apps/antigravity/MainActivity;",
    "Lcom/google/android/gms/auth/api/signin/GoogleSignInClient;",
    f"{PKG}.fileprovider",
    "TerminalStatusProvider",
    "hello",
]


def make_arsc(configs: dict[bytes, dict[int, str]], keys: list[str], styled: dict[int, list] | None = None) -> bytes:
    """A real (small) resources.arsc: package 0x7f, one type 'string' (id 1).
    `configs` maps a 4-byte locale (language+country, b'\0\0\0\0' = default) to
    {entry index: value}. `keys` names the entries."""
    from mobigravity import arsc
    values = sorted({v for c in configs.values() for v in c.values()})
    styled = styled or {}
    order = [v for v in values if v in styled] + [v for v in values if v not in styled]
    gpool = arsc.StringPool(order, [styled[v] for v in order if v in styled], True)
    idx = {v: i for i, v in enumerate(order)}
    n = len(keys)
    spec = struct.pack("<HHIBBHI", 0x202, 16, 16 + 4 * n, 1, 0, 0, n) + struct.pack(f"<{n}I", *([0x4] * n))
    chunks = bytearray(spec)
    for loc, vals in configs.items():
        cfg = bytearray(64)
        struct.pack_into("<I", cfg, 0, 64)
        cfg[8:12] = loc
        hsize = 20 + 64
        offs, ent = [], bytearray()
        for i in range(n):
            if i in vals:
                offs.append(len(ent))
                ent += struct.pack("<HHI", 8, 0, i) + struct.pack("<HBBI", 8, 0, 3, idx[vals[i]])
            else:
                offs.append(0xFFFFFFFF)
        start = hsize + 4 * n
        body = struct.pack("<BBHII", 1, 0, 0, n, start) + bytes(cfg)
        c = struct.pack("<HHI", 0x201, hsize, start + len(ent)) + body + struct.pack(f"<{n}I", *offs) + ent
        chunks += c
    hdr = bytearray(288)
    struct.pack_into("<HHII", hdr, 0, 0x200, 288, 0, 0x7F)
    nm = "com.google.android.apps.antigravity".encode("utf-16-le")
    hdr[12:12 + len(nm)] = nm
    pkg = arsc.Package(bytes(hdr), 0x7F, "", arsc.StringPool(["string"], [], False),
                       arsc.StringPool(list(keys), [], True), [chunks])
    # serialize() expects chunks as separate items; split the concatenation back
    parts, p = [], 0
    while p < len(chunks):
        sz = struct.unpack_from("<I", chunks, p + 4)[0]
        parts.append(bytearray(chunks[p:p + sz])); p += sz
    pkg.chunks = parts
    return arsc.serialize(arsc.Table(gpool, [pkg]))


ARSC_KEYS = ["app_name", "hello", "only_in_split"]


def build_apk(manifest: Document, extra: dict[str, tuple[bytes, int]] | None = None) -> bytes:
    entries = [zipbuild.Entry("AndroidManifest.xml", axml.serialize(manifest), zipfile.ZIP_DEFLATED)]
    for name, (data, ct) in (extra or {}).items():
        entries.append(zipbuild.Entry(name, data, ct))
    return zipbuild.build(entries)


def upstream_key(tmp: Path) -> signing.SigningKey:
    d = tmp / "upstream-key"
    if (d / signing.KEY_FILE).exists():
        return signing.load_key(d)
    return signing.generate_key(d, common_name="Fixture upstream signer (not Google)")


def write_single_apk(tmp: Path, **kw) -> Path:
    data = build_apk(base_manifest(**kw), {
        "classes.dex": (make_dex(DEX_STRINGS), zipfile.ZIP_DEFLATED),
        "resources.arsc": (b"\x02\x00\x0c\x00" + b"\x00" * 60, zipfile.ZIP_STORED),
        "lib/arm64-v8a/libagent.so": (b"\x7fELF" + b"\x00" * 1000, zipfile.ZIP_STORED),
        "META-INF/services/java.nio.file.spi.FileSystemProvider": (b"x\n", zipfile.ZIP_DEFLATED),
        "META-INF/MANIFEST.MF": (b"Manifest-Version: 1.0\n", zipfile.ZIP_DEFLATED),
        "META-INF/CERT.SF": (b"stale", zipfile.ZIP_DEFLATED),
        "META-INF/CERT.RSA": (b"stale", zipfile.ZIP_DEFLATED),
        "res/drawable/x.png": (b"\x89PNG....", zipfile.ZIP_STORED),
    })
    p = tmp / "antigravity.apk"
    p.write_bytes(signing.sign_v2(data, upstream_key(tmp)))
    return p


def write_bundle(tmp: Path) -> Path:
    key = upstream_key(tmp)
    base = build_apk(base_manifest(split_required=True), {
        "classes.dex": (make_dex(DEX_STRINGS), zipfile.ZIP_DEFLATED),
        "resources.arsc": (make_arsc({b"\0\0\0\0": {0: "Antigravity", 1: "Hello"}}, ARSC_KEYS),
                           zipfile.ZIP_STORED),
    })
    abi = build_apk(split_manifest("config.arm64_v8a"), {
        "lib/arm64-v8a/libagent.so": (b"\x7fELF" + b"\x00" * 5000, zipfile.ZIP_STORED)})
    dpi = build_apk(split_manifest("config.xxhdpi"), {
        "resources.arsc": (make_arsc({b"et\0\0": {1: "Tere", 2: "Ainult jaotuses"}}, ARSC_KEYS,
                                     styled={"Tere": [(0, 0, 3)]}), zipfile.ZIP_STORED),
        "res/xx.png": (b"\x89PNG", zipfile.ZIP_STORED)})
    p = tmp / "antigravity.apks"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("toc.pb", b"\x00")
        z.writestr("splits/base-master.apk", signing.sign_v2(base, key))
        z.writestr("splits/base-arm64_v8a.apk", signing.sign_v2(abi, key))
        z.writestr("splits/base-xxhdpi.apk", signing.sign_v2(dpi, key))
    return p


FIXTURE_VERSIONS = {
    "package": PKG,
    "versions": [{"version_name": VERSION, "status": "supported", "notes": "test fixture"}],
    "known_signer_cert_sha256": [],
}
