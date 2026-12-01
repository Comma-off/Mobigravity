# SPDX-License-Identifier: LGPL-3.0-or-later
"""Minimal DEX reader: just enough to list the string table.

Diagnostics use the string table to find hard-coded references (for example a provider
authority or a Google Sign-In class) without decompiling any code.
"""

from __future__ import annotations

import struct
import zipfile
from typing import Iterable, Iterator

DEX_MAGIC_PREFIX = b"dex\n"


def _uleb128(buf: bytes, off: int) -> tuple[int, int]:
    result = shift = 0
    while True:
        b = buf[off]
        off += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, off
        shift += 7


def _mutf8(raw: bytes) -> str:
    # Modified UTF-8: NUL is C0 80 and supplementary characters are surrogate pairs.
    raw = raw.replace(b"\xc0\x80", b"\x00")
    try:
        return raw.decode("utf-8", errors="surrogatepass").encode("utf-16", "surrogatepass").decode("utf-16")
    except UnicodeError:
        return raw.decode("utf-8", errors="replace")


def strings(buf: bytes) -> Iterator[str]:
    """Yield every string in a .dex file's string table."""
    if not buf.startswith(DEX_MAGIC_PREFIX) or len(buf) < 0x70:
        raise ValueError("not a DEX file")
    count, ids_off = struct.unpack_from("<II", buf, 0x38)
    for i in range(count):
        (data_off,) = struct.unpack_from("<I", buf, ids_off + 4 * i)
        _utf16_len, p = _uleb128(buf, data_off)
        end = buf.index(b"\x00", p)
        yield _mutf8(buf[p:end])


def dex_entries(z: zipfile.ZipFile) -> list[str]:
    return sorted((n for n in z.namelist() if n.startswith("classes") and n.endswith(".dex")),
                  key=lambda n: (len(n), n))


class StringTable:
    """String tables of every classes*.dex in an APK, read once."""

    def __init__(self, z: zipfile.ZipFile):
        self.by_dex: dict[str, list[str]] = {}
        for name in dex_entries(z):
            try:
                self.by_dex[name] = list(strings(z.read(name)))
            except (ValueError, struct.error, IndexError):
                self.by_dex[name] = []

    def all(self) -> frozenset[str]:
        return frozenset(s for t in self.by_dex.values() for s in t)

    def find_prefixes(self, needles: Iterable[str]) -> dict[str, list[str]]:
        """{needle: [dex files with a string starting with it (dotted or descriptor form)]}."""
        hits: dict[str, list[str]] = {}
        for n in needles:
            desc = "L" + n.replace(".", "/")
            for name, table in self.by_dex.items():
                if any(s.startswith(n) or s.startswith(desc) for s in table):
                    hits.setdefault(n, []).append(name)
        return hits

    def containing(self, needle: str, limit: int = 50) -> list[str]:
        out: list[str] = []
        for table in self.by_dex.values():
            for s in table:
                if needle in s:
                    out.append(s)
                    if len(out) >= limit:
                        return out
        return out
