# SPDX-License-Identifier: LGPL-3.0-or-later
"""Merging the resource tables (resources.arsc) of configuration splits into the base APK.

Play delivers density and language resources in separate split APKs. Each split carries a
small resources.arsc whose type chunks add configurations (``mdpi``, ``de``, …) for resource
ids that the base table already declares. To build one universal APK, those type chunks are
copied into the base table and the indices they contain are rewritten:

* entry key indices → the base package's key string pool (missing keys are appended);
* string values (``TYPE_STRING``) → the merged global value string pool.

Type chunks are copied otherwise byte for byte, so offsets inside them stay valid. The
format follows AOSP ``ResourceTypes.h`` / ``LoadedArsc.cpp``. Anything unexpected raises
:class:`ArscError`; nothing is guessed.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

from .errors import MobiGravityError

RES_STRING_POOL_TYPE = 0x0001
RES_TABLE_TYPE = 0x0002
RES_TABLE_PACKAGE_TYPE = 0x0200
RES_TABLE_TYPE_TYPE = 0x0201
RES_TABLE_TYPE_SPEC_TYPE = 0x0202

UTF8_FLAG = 1 << 8
SORTED_FLAG = 1 << 0
NO_ENTRY32 = 0xFFFFFFFF
NO_ENTRY16 = 0xFFFF
SPAN_END = 0xFFFFFFFF

TYPE_FLAG_SPARSE = 0x01
TYPE_FLAG_OFFSET16 = 0x02
ENTRY_FLAG_COMPLEX = 0x0001
ENTRY_FLAG_COMPACT = 0x0008
TYPE_STRING = 0x03


class ArscError(MobiGravityError):
    """A resource table could not be parsed or merged."""


# ---------------------------------------------------------------------------
# String pools (with styles)
# ---------------------------------------------------------------------------

@dataclass
class StringPool:
    strings: list[str]
    styles: list[list[tuple[int, int, int]]]   # per styled string: (name idx, first, last)
    utf8: bool


def _read_len8(buf: bytes, p: int) -> tuple[int, int]:
    n = buf[p]; p += 1
    if n & 0x80:
        n = ((n & 0x7F) << 8) | buf[p]; p += 1
    return n, p


def decode_pool(buf: bytes, off: int) -> StringPool:
    ctype, hsize, size = struct.unpack_from("<HHI", buf, off)
    if ctype != RES_STRING_POOL_TYPE:
        raise ArscError(f"expected a string pool at {off:#x}")
    count, style_count, flags, strings_start, styles_start = struct.unpack_from("<IIIII", buf, off + 8)
    utf8 = bool(flags & UTF8_FLAG)
    offs = struct.unpack_from(f"<{count}I", buf, off + hsize)
    soffs = struct.unpack_from(f"<{style_count}I", buf, off + hsize + 4 * count)
    base = off + strings_start
    strings = []
    for so in offs:
        p = base + so
        if utf8:
            _, p = _read_len8(buf, p)
            n, p = _read_len8(buf, p)
            strings.append(buf[p:p + n].decode("utf-8", errors="surrogatepass"))
        else:
            n = struct.unpack_from("<H", buf, p)[0]; p += 2
            if n & 0x8000:
                n = ((n & 0x7FFF) << 16) | struct.unpack_from("<H", buf, p)[0]; p += 2
            strings.append(buf[p:p + 2 * n].decode("utf-16-le", errors="surrogatepass"))
    styles = []
    sbase = off + styles_start
    for so in soffs:
        p = sbase + so
        spans = []
        while True:
            (name,) = struct.unpack_from("<I", buf, p)
            if name == SPAN_END:
                break
            spans.append(struct.unpack_from("<III", buf, p))
            p += 12
        styles.append(spans)
    return StringPool(strings, styles, utf8)


def encode_pool(pool: StringPool) -> bytes:
    data = bytearray()
    offs = []
    for st in pool.strings:
        offs.append(len(data))
        if pool.utf8:
            b = st.encode("utf-8", errors="surrogatepass")
            u16 = len(st.encode("utf-16-le", errors="surrogatepass")) // 2
            for n in (u16, len(b)):
                if n > 0x7FFF:
                    raise ArscError("string too long for a UTF-8 pool")
                data += bytes([0x80 | (n >> 8), n & 0xFF]) if n > 0x7F else bytes([n])
            data += b + b"\x00"
        else:
            b = st.encode("utf-16-le", errors="surrogatepass")
            n = len(b) // 2
            data += (struct.pack("<HH", 0x8000 | (n >> 16), n & 0xFFFF) if n > 0x7FFF
                     else struct.pack("<H", n))
            data += b + b"\x00\x00"
    while len(data) % 4:
        data += b"\x00"
    sdata = bytearray()
    soffs = []
    for spans in pool.styles:
        soffs.append(len(sdata))
        for s in spans:
            sdata += struct.pack("<III", *s)
        sdata += struct.pack("<I", SPAN_END)
    if pool.styles:
        sdata += struct.pack("<II", SPAN_END, SPAN_END)
    hsize = 28
    strings_start = hsize + 4 * len(pool.strings) + 4 * len(pool.styles)
    styles_start = strings_start + len(data) if pool.styles else 0
    size = strings_start + len(data) + len(sdata)
    flags = UTF8_FLAG if pool.utf8 else 0
    return (struct.pack("<HHIIIIII", RES_STRING_POOL_TYPE, hsize, size, len(pool.strings),
                        len(pool.styles), flags, strings_start, styles_start)
            + struct.pack(f"<{len(pool.strings)}I", *offs)
            + struct.pack(f"<{len(pool.styles)}I", *soffs) + bytes(data) + bytes(sdata))


# ---------------------------------------------------------------------------
# Table model
# ---------------------------------------------------------------------------

@dataclass
class Package:
    header: bytes                  # full package header (headerSize bytes)
    id: int
    name: str
    type_strings: StringPool
    key_strings: StringPool
    chunks: list[bytearray] = field(default_factory=list)   # specs, types, others in order


@dataclass
class Table:
    strings: StringPool
    packages: list[Package]


def parse(buf: bytes) -> Table:
    ctype, hsize, size, pkg_count = struct.unpack_from("<HHII", buf, 0)
    if ctype != RES_TABLE_TYPE:
        raise ArscError("not a resources.arsc file")
    off = hsize
    strings = None
    packages = []
    while off < size:
        ct, chs, csz = struct.unpack_from("<HHI", buf, off)
        if ct == RES_STRING_POOL_TYPE:
            strings = decode_pool(buf, off)
        elif ct == RES_TABLE_PACKAGE_TYPE:
            packages.append(_parse_package(buf, off, chs, csz))
        else:
            raise ArscError(f"unsupported top-level chunk {ct:#x}")
        off += csz
    if strings is None or len(packages) != pkg_count:
        raise ArscError("resource table is incomplete")
    return Table(strings, packages)


def _parse_package(buf: bytes, off: int, hsize: int, size: int) -> Package:
    (pid,) = struct.unpack_from("<I", buf, off + 8)
    name = buf[off + 12:off + 12 + 256].decode("utf-16-le").split("\x00", 1)[0]
    type_off, _lpt, key_off, _lpk = struct.unpack_from("<IIII", buf, off + 268)
    types = decode_pool(buf, off + type_off)
    keys = decode_pool(buf, off + key_off)
    pkg = Package(bytes(buf[off:off + hsize]), pid, name, types, keys)
    # Chunks follow the two pools (whichever ends last).
    p = off + hsize
    end = off + size
    while p < end:
        ct, chs, csz = struct.unpack_from("<HHI", buf, p)
        if p in (off + type_off, off + key_off):
            p += csz
            continue
        pkg.chunks.append(bytearray(buf[p:p + csz]))
        p += csz
    return pkg


def serialize(t: Table) -> bytes:
    body = bytearray(encode_pool(t.strings))
    for pkg in t.packages:
        tp = encode_pool(pkg.type_strings)
        kp = encode_pool(pkg.key_strings)
        hdr = bytearray(pkg.header)
        hsize = len(hdr)
        rest = b"".join(bytes(c) for c in pkg.chunks)
        size = hsize + len(tp) + len(kp) + len(rest)
        struct.pack_into("<I", hdr, 4, size)
        struct.pack_into("<I", hdr, 268, hsize)              # typeStrings
        struct.pack_into("<I", hdr, 276, hsize + len(tp))    # keyStrings
        body += hdr + tp + kp + rest
    return struct.pack("<HHII", RES_TABLE_TYPE, 12, 12 + len(body), len(t.packages)) + bytes(body)


# ---------------------------------------------------------------------------
# Walking entries in a type chunk (to rewrite indices in place)
# ---------------------------------------------------------------------------

def _entry_offsets(chunk: bytes) -> list[tuple[int, int]]:
    """(entry index, absolute offset in chunk) for every present entry."""
    _ct, hsize, _sz = struct.unpack_from("<HHI", chunk, 0)
    _tid, flags, _res, count, entries_start = struct.unpack_from("<BBHII", chunk, 8)
    out = []
    p = hsize
    if flags & TYPE_FLAG_SPARSE:
        for _ in range(count):
            idx, o = struct.unpack_from("<HH", chunk, p); p += 4
            out.append((idx, entries_start + 4 * o))
    elif flags & TYPE_FLAG_OFFSET16:
        for i in range(count):
            (o,) = struct.unpack_from("<H", chunk, p); p += 2
            if o != NO_ENTRY16:
                out.append((i, entries_start + 4 * o))
    else:
        for i in range(count):
            (o,) = struct.unpack_from("<I", chunk, p); p += 4
            if o != NO_ENTRY32:
                out.append((i, entries_start + o))
    return out


def rewrite_type_chunk(chunk: bytearray, key_map, str_map) -> None:
    """Rewrite key and string-value indices of every entry, in place."""
    for _idx, e in _entry_offsets(chunk):
        size, flags = struct.unpack_from("<HH", chunk, e)
        if flags & ENTRY_FLAG_COMPACT:
            # compact entry: u16 key, u16 flags (data type in the high byte), u32 data
            key = size
            nk = key_map(key)
            if nk > 0xFFFF:
                raise ArscError("merged key pool too large for a compact entry")
            struct.pack_into("<H", chunk, e, nk)
            if (flags >> 8) == TYPE_STRING:
                (d,) = struct.unpack_from("<I", chunk, e + 4)
                struct.pack_into("<I", chunk, e + 4, str_map(d))
            continue
        (key,) = struct.unpack_from("<I", chunk, e + 4)
        struct.pack_into("<I", chunk, e + 4, key_map(key))
        if flags & ENTRY_FLAG_COMPLEX:
            _parent, count = struct.unpack_from("<II", chunk, e + 8)
            m = e + size
            for _ in range(count):
                _vs, _r0, vtype, vdata = struct.unpack_from("<HBBI", chunk, m + 4)
                if vtype == TYPE_STRING:
                    struct.pack_into("<I", chunk, m + 8, str_map(vdata))
                m += 12
        else:
            _vs, _r0, vtype, vdata = struct.unpack_from("<HBBI", chunk, e + size)
            if vtype == TYPE_STRING:
                struct.pack_into("<I", chunk, e + size + 4, str_map(vdata))


def entries(chunk: bytes, keys: StringPool, strings: StringPool) -> dict[int, tuple]:
    """Decode a type chunk to {entry index: (key name, value repr)} for verification."""
    out = {}
    for idx, e in _entry_offsets(chunk):
        size, flags = struct.unpack_from("<HH", chunk, e)
        if flags & ENTRY_FLAG_COMPACT:
            (d,) = struct.unpack_from("<I", chunk, e + 4)
            t = flags >> 8
            out[idx] = (keys.strings[size], (t, strings.strings[d] if t == TYPE_STRING else d))
            continue
        (key,) = struct.unpack_from("<I", chunk, e + 4)
        if flags & ENTRY_FLAG_COMPLEX:
            parent, count = struct.unpack_from("<II", chunk, e + 8)
            m, vals = e + size, []
            for _ in range(count):
                name, _vs, _r0, vt, vd = struct.unpack_from("<IHBBI", chunk, m)
                vals.append((name, vt, strings.strings[vd] if vt == TYPE_STRING else vd))
                m += 12
            out[idx] = (keys.strings[key], ("map", parent, tuple(vals)))
        else:
            _vs, _r0, vt, vd = struct.unpack_from("<HBBI", chunk, e + size)
            out[idx] = (keys.strings[key], (vt, strings.strings[vd] if vt == TYPE_STRING else vd))
    return out


def type_chunk_id_and_config(chunk: bytes) -> tuple[int, bytes]:
    _ct, hsize, _sz = struct.unpack_from("<HHI", chunk, 0)
    (cfg_size,) = struct.unpack_from("<I", chunk, 20)
    return chunk[8], bytes(chunk[20:20 + cfg_size])


def snapshot(t: Table) -> dict[tuple[int, bytes, int], tuple]:
    """{(type id, config bytes, entry index): (key, value)} over every package (id 0x7f etc.)."""
    out = {}
    for pkg in t.packages:
        for c in pkg.chunks:
            if struct.unpack_from("<H", c, 0)[0] != RES_TABLE_TYPE_TYPE:
                continue
            tid, cfg = type_chunk_id_and_config(c)
            for idx, v in entries(c, pkg.key_strings, t.strings).items():
                out[(pkg.id, tid, cfg, idx)] = v
    return out


# ---------------------------------------------------------------------------
# Merge
# ---------------------------------------------------------------------------

def merge(base_buf: bytes, split_bufs: list[bytes]) -> bytes:
    base = parse(base_buf)
    splits = [parse(b) for b in split_bufs]

    # 1. Global value strings. Styled strings must occupy the first indices, so the merged
    #    order is: base styled, split styled..., then all unstyled (deduplicated).
    pools = [base.strings] + [s.strings for s in splits]
    styled, plain = [], []
    maps: list[dict[int, int]] = [dict() for _ in pools]
    for pi, pool in enumerate(pools):
        for i in range(len(pool.styles)):
            maps[pi][i] = len(styled)
            styled.append((pool.strings[i], pool.styles[i], pi))
    plain_index: dict[str, int] = {}
    for pi, pool in enumerate(pools):
        for i in range(len(pool.styles), len(pool.strings)):
            s = pool.strings[i]
            if s not in plain_index:
                plain_index[s] = len(plain)
                plain.append(s)
            maps[pi][i] = len(styled) + plain_index[s]
    new_strings = [s for s, _, _ in styled] + plain
    new_styles = [[(maps[pi][n], a, b) for (n, a, b) in spans] for _s, spans, pi in styled]
    merged = Table(StringPool(new_strings, new_styles, base.strings.utf8), base.packages)

    # Rewrite base's own string references (indices may have moved).
    for pkg in base.packages:
        identity = lambda k: k  # noqa: E731
        for c in pkg.chunks:
            if struct.unpack_from("<H", c, 0)[0] == RES_TABLE_TYPE_TYPE:
                rewrite_type_chunk(c, identity, lambda d, m=maps[0]: m[d])

    # 2. Copy each split's type chunks into the matching base package.
    by_id = {p.id: p for p in base.packages}
    for si, sp in enumerate(splits, start=1):
        for spkg in sp.packages:
            bpkg = by_id.get(spkg.id)
            if bpkg is None:
                raise ArscError(f"split has package id {spkg.id:#x} that the base lacks")
            for tid, name in enumerate(spkg.type_strings.strings, start=1):
                if name.startswith("?"):
                    continue  # aapt2 placeholder for a type this split does not use
                if tid <= len(bpkg.type_strings.strings) and bpkg.type_strings.strings[tid - 1] != name:
                    raise ArscError(f"type id {tid} is '{name}' in a split but "
                                    f"'{bpkg.type_strings.strings[tid - 1]}' in the base")
                if tid > len(bpkg.type_strings.strings):
                    raise ArscError(f"split declares type '{name}' unknown to the base")
            key_index = {k: i for i, k in enumerate(bpkg.key_strings.strings)}

            def key_map(k, spkg=spkg, bpkg=bpkg, key_index=key_index):
                name = spkg.key_strings.strings[k]
                if name not in key_index:
                    key_index[name] = len(bpkg.key_strings.strings)
                    bpkg.key_strings.strings.append(name)
                return key_index[name]

            specs = {c[8]: c for c in bpkg.chunks
                     if struct.unpack_from("<H", c, 0)[0] == RES_TABLE_TYPE_SPEC_TYPE}
            for c in spkg.chunks:
                ct = struct.unpack_from("<H", c, 0)[0]
                if ct == RES_TABLE_TYPE_SPEC_TYPE:
                    bs = specs.get(c[8])
                    if bs is None:
                        raise ArscError(f"split has a spec for type {c[8]} that the base lacks")
                    n = min(struct.unpack_from("<I", bs, 12)[0], struct.unpack_from("<I", c, 12)[0])
                    bh, sh = struct.unpack_from("<H", bs, 2)[0], struct.unpack_from("<H", c, 2)[0]
                    for i in range(n):
                        a = struct.unpack_from("<I", bs, bh + 4 * i)[0]
                        b = struct.unpack_from("<I", c, sh + 4 * i)[0]
                        struct.pack_into("<I", bs, bh + 4 * i, a | b)
                elif ct == RES_TABLE_TYPE_TYPE:
                    nc = bytearray(c)
                    rewrite_type_chunk(nc, key_map, lambda d, m=maps[si]: m[d])
                    bpkg.chunks.append(nc)
                    bs = specs[nc[8]]
                    (tc,) = struct.unpack_from("<H", bs, 10)   # typesCount (0 = unknown)
                    if tc:
                        struct.pack_into("<H", bs, 10, tc + 1)
                # library / overlayable / alias chunks are already in the base
    if not base.strings.utf8 and any(s.strings.utf8 for s in splits):
        pass  # re-encoded in the base's encoding; both are lossless
    return serialize(merged)


def verify_merge(base_buf: bytes, split_bufs: list[bytes], merged_buf: bytes) -> int:
    """Check that every entry of every input appears unchanged in the merged table.
    Returns the number of entries checked."""
    merged = snapshot(parse(merged_buf))
    n = 0
    for b in [base_buf] + split_bufs:
        for k, v in snapshot(parse(b)).items():
            if merged.get(k) != v:
                raise ArscError(f"merged table differs at type {k[1]} entry {k[3]}")
            n += 1
    return n
