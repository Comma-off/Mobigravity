# SPDX-License-Identifier: LGPL-3.0-or-later
"""Rebuilding an APK's ZIP container with Android's alignment rules.

* Uncompressed entries start on a 4-byte boundary (what ``zipalign 4`` does), so the
  platform can mmap resources.arsc and other stored files.
* Uncompressed native libraries start on a 16 KiB boundary (``zipalign -P 16``), which is
  required to load them directly from the APK on 16 KiB-page devices and works on 4 KiB ones.
* The alignment padding goes in an extra field with id 0xD935, the same id zipalign uses.
* Old JAR (v1) signature files and the Play source-stamp file are dropped: they would no
  longer match.
* Timestamps are fixed so the same input and patches give the same bytes.
"""

from __future__ import annotations

import io
import struct
import zipfile
from dataclasses import dataclass

ALIGN_EXTRA_ID = 0xD935
FIXED_DATE = (1981, 1, 1, 1, 1, 2)


def is_v1_signature_file(name: str) -> bool:
    if name == "stamp-cert-sha256":
        return True  # Play source stamp; only valid with the original signing block
    if not name.startswith("META-INF/") or name.count("/") != 1:
        return False
    upper = name.upper()
    return upper == "META-INF/MANIFEST.MF" or upper.endswith((".SF", ".RSA", ".DSA", ".EC"))


def alignment_for(name: str, compress_type: int) -> int:
    if compress_type != zipfile.ZIP_STORED:
        return 0
    if name.endswith(".so"):
        return 16384
    return 4


@dataclass
class Entry:
    name: str
    data: bytes
    compress_type: int


def entries_from(z: zipfile.ZipFile) -> list[Entry]:
    out = []
    for info in z.infolist():
        if info.is_dir():
            continue
        out.append(Entry(info.filename, z.read(info), info.compress_type))
    return out


def build(entries: list[Entry]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for e in entries:
            if is_v1_signature_file(e.name):
                continue
            zi = zipfile.ZipInfo(e.name, date_time=FIXED_DATE)
            zi.compress_type = e.compress_type
            zi.create_system = 0
            zi.external_attr = 0
            align = alignment_for(e.name, e.compress_type)
            if align:
                name_len = len(e.name.encode("ascii" if e.name.isascii() else "utf-8"))
                data_start = buf.tell() + 30 + name_len + 6
                pad = (-data_start) % align
                zi.extra = struct.pack("<HHH", ALIGN_EXTRA_ID, 2 + pad, align) + b"\x00" * pad
            z.writestr(zi, e.data)
    return buf.getvalue()


def misaligned_entries(apk: bytes) -> list[str]:
    """Names of stored entries whose data does not start on the required boundary."""
    bad = []
    with zipfile.ZipFile(io.BytesIO(apk)) as z:
        for info in z.infolist():
            align = alignment_for(info.filename, info.compress_type)
            if not align:
                continue
            off = info.header_offset
            name_len, extra_len = struct.unpack_from("<HH", apk, off + 26)
            if (off + 30 + name_len + extra_len) % align:
                bad.append(info.filename)
    return bad
