# SPDX-License-Identifier: LGPL-3.0-or-later
"""Reader and writer for Android binary XML (AXML), as used by AndroidManifest.xml.

The format is the ResXMLTree layout from AOSP's ResourceTypes.h. A document is parsed
into a small tree model with every string resolved to Python ``str``; serialising rebuilds
the string pool and the resource map from scratch. That keeps edits simple: callers change
names and values on the tree and never handle pool indices.

Only the chunk types that occur in compiled XML are supported. Anything else raises
:class:`AxmlError` instead of being dropped, so an unexpected file fails loudly rather than
being rewritten incorrectly.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Iterator

from .errors import AxmlError

ANDROID_NS = "http://schemas.android.com/apk/res/android"

# Chunk types (ResourceTypes.h)
RES_STRING_POOL_TYPE = 0x0001
RES_XML_TYPE = 0x0003
RES_XML_START_NAMESPACE_TYPE = 0x0100
RES_XML_END_NAMESPACE_TYPE = 0x0101
RES_XML_START_ELEMENT_TYPE = 0x0102
RES_XML_END_ELEMENT_TYPE = 0x0103
RES_XML_CDATA_TYPE = 0x0104
RES_XML_RESOURCE_MAP_TYPE = 0x0180

UTF8_FLAG = 1 << 8
NO_INDEX = 0xFFFFFFFF

# Res_value data types
TYPE_NULL = 0x00
TYPE_REFERENCE = 0x01
TYPE_STRING = 0x03
TYPE_INT_DEC = 0x10
TYPE_INT_HEX = 0x11
TYPE_INT_BOOLEAN = 0x12

# Well-known framework attribute resource IDs (frameworks/base/core/res/res/values/public.xml).
# Only IDs MobiGravity writes are listed; reading never depends on this table.
ATTR_IDS = {
    "label": 0x01010001,
    "name": 0x01010003,
    "screenOrientation": 0x0101001E,
    "required": 0x0101028E,
}


@dataclass
class Attribute:
    ns: str | None
    name: str
    res_id: int | None
    type: int
    data: int
    # For TYPE_STRING the value lives in `string`; `raw` is the optional raw string
    # that aapt keeps for some non-string values.
    string: str | None = None
    raw: str | None = None

    @property
    def value(self):
        if self.type == TYPE_STRING:
            return self.string
        if self.type == TYPE_INT_BOOLEAN:
            return self.data != 0
        return self.data


@dataclass
class Element:
    ns: str | None
    name: str
    attributes: list[Attribute] = field(default_factory=list)
    children: list["Node"] = field(default_factory=list)
    line: int = 0
    comment: str | None = None
    end_line: int = 0
    end_comment: str | None = None

    # ---- attribute helpers -------------------------------------------------
    def find_attr(self, name: str, ns: str | None = ANDROID_NS) -> Attribute | None:
        for a in self.attributes:
            if a.name == name and a.ns == ns:
                return a
        return None

    def get(self, name: str, ns: str | None = ANDROID_NS, default=None):
        a = self.find_attr(name, ns)
        return default if a is None else a.value

    def set_string(self, name: str, value: str, ns: str | None = ANDROID_NS,
                   res_id: int | None = None) -> None:
        """Set an attribute to a literal string, creating it if needed."""
        a = self.find_attr(name, ns)
        if a is None:
            if ns == ANDROID_NS and res_id is None:
                res_id = ATTR_IDS.get(name)
                if res_id is None:
                    raise AxmlError(f"no known resource id for android:{name}")
            a = Attribute(ns=ns, name=name, res_id=res_id, type=TYPE_STRING, data=0)
            self.attributes.append(a)
            self._sort_attributes()
        a.type = TYPE_STRING
        a.string = value
        a.raw = value
        a.data = 0

    def set_int(self, name: str, value: int, type_: int = TYPE_INT_DEC,
                ns: str | None = ANDROID_NS) -> None:
        a = self.find_attr(name, ns)
        if a is None:
            res_id = ATTR_IDS.get(name) if ns == ANDROID_NS else None
            if ns == ANDROID_NS and res_id is None:
                raise AxmlError(f"no known resource id for android:{name}")
            a = Attribute(ns=ns, name=name, res_id=res_id, type=type_, data=0)
            self.attributes.append(a)
            self._sort_attributes()
        a.type = type_
        a.data = value & 0xFFFFFFFF
        a.string = None
        a.raw = None

    def remove_attr(self, name: str, ns: str | None = ANDROID_NS) -> bool:
        before = len(self.attributes)
        self.attributes = [a for a in self.attributes if not (a.name == name and a.ns == ns)]
        return len(self.attributes) != before

    def _sort_attributes(self) -> None:
        # The framework's attribute resolution expects attributes sorted by resource id,
        # with attributes that have no id after them (aapt2 writes them this way).
        self.attributes.sort(key=lambda a: (a.res_id is None, a.res_id or 0))

    # ---- tree helpers ------------------------------------------------------
    def elements(self) -> Iterator["Element"]:
        for c in self.children:
            if isinstance(c, Element):
                yield c

    def iter(self, tag: str | None = None) -> Iterator["Element"]:
        if tag is None or self.name == tag:
            yield self
        for c in self.elements():
            yield from c.iter(tag)


@dataclass
class Namespace:
    prefix: str | None
    uri: str
    line: int = 0
    comment: str | None = None


@dataclass
class CData:
    text: str
    type: int = TYPE_NULL
    data: int = 0
    line: int = 0
    comment: str | None = None


Node = Element | CData


@dataclass
class Document:
    namespaces: list[Namespace]
    root: Element
    utf8: bool = True


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

def _decode_strings(buf: bytes, off: int) -> tuple[list[str], int, bool]:
    ctype, hsize, size = struct.unpack_from("<HHI", buf, off)
    if ctype != RES_STRING_POOL_TYPE:
        raise AxmlError(f"expected string pool at {off:#x}, found chunk {ctype:#x}")
    count, style_count, flags, strings_start, _styles_start = struct.unpack_from("<IIIII", buf, off + 8)
    if style_count:
        raise AxmlError("styled strings in binary XML are not supported")
    utf8 = bool(flags & UTF8_FLAG)
    offsets = struct.unpack_from(f"<{count}I", buf, off + hsize)
    base = off + strings_start
    out: list[str] = []
    for so in offsets:
        p = base + so
        if utf8:
            # utf-16 length (skipped), then utf-8 byte length; each 1 or 2 bytes
            n = buf[p]; p += 1
            if n & 0x80:
                p += 1
            n = buf[p]; p += 1
            if n & 0x80:
                n = ((n & 0x7F) << 8) | buf[p]; p += 1
            out.append(buf[p:p + n].decode("utf-8", errors="surrogatepass"))
        else:
            n = struct.unpack_from("<H", buf, p)[0]; p += 2
            if n & 0x8000:
                n = ((n & 0x7FFF) << 16) | struct.unpack_from("<H", buf, p)[0]; p += 2
            out.append(buf[p:p + 2 * n].decode("utf-16-le", errors="surrogatepass"))
    return out, off + size, utf8


def parse(buf: bytes) -> Document:
    if len(buf) < 8:
        raise AxmlError("file too small to be binary XML")
    ctype, hsize, total = struct.unpack_from("<HHI", buf, 0)
    if ctype != RES_XML_TYPE:
        raise AxmlError("not a binary XML document (is this a plain-text manifest?)")
    if total > len(buf):
        raise AxmlError("binary XML is truncated")

    strings, off, utf8 = _decode_strings(buf, hsize)
    res_map: list[int] = []

    def s(idx: int) -> str | None:
        if idx == NO_INDEX:
            return None
        if idx >= len(strings):
            raise AxmlError(f"string index {idx} out of range")
        return strings[idx]

    namespaces: list[Namespace] = []
    stack: list[Element] = []
    root: Element | None = None

    while off < total:
        ctype, hsize, size = struct.unpack_from("<HHI", buf, off)
        if size < 8 or off + size > total:
            raise AxmlError(f"corrupt chunk at {off:#x}")
        if ctype == RES_XML_RESOURCE_MAP_TYPE:
            n = (size - hsize) // 4
            res_map = list(struct.unpack_from(f"<{n}I", buf, off + hsize))
        elif ctype in (RES_XML_START_NAMESPACE_TYPE, RES_XML_END_NAMESPACE_TYPE,
                       RES_XML_START_ELEMENT_TYPE, RES_XML_END_ELEMENT_TYPE, RES_XML_CDATA_TYPE):
            line, comment = struct.unpack_from("<II", buf, off + 8)
            body = off + hsize
            if ctype == RES_XML_START_NAMESPACE_TYPE:
                prefix, uri = struct.unpack_from("<II", buf, body)
                namespaces.append(Namespace(s(prefix), s(uri) or "", line, s(comment)))
            elif ctype == RES_XML_END_NAMESPACE_TYPE:
                pass  # rebuilt from `namespaces` on write
            elif ctype == RES_XML_START_ELEMENT_TYPE:
                ns, name, a_start, a_size, a_count = struct.unpack_from("<IIHHH", buf, body)
                el = Element(ns=s(ns), name=s(name) or "", line=line, comment=s(comment))
                ap = body + a_start
                for _ in range(a_count):
                    a_ns, a_name, a_raw, v_size, _res0, v_type, v_data = struct.unpack_from(
                        "<IIIHBBI", buf, ap)
                    rid = res_map[a_name] if a_name < len(res_map) else None
                    attr = Attribute(ns=s(a_ns), name=s(a_name) or "", res_id=rid,
                                     type=v_type, data=v_data, raw=s(a_raw))
                    if v_type == TYPE_STRING:
                        attr.string = s(v_data)
                        attr.data = 0
                    el.attributes.append(attr)
                    ap += a_size
                if stack:
                    stack[-1].children.append(el)
                elif root is None:
                    root = el
                else:
                    raise AxmlError("binary XML has more than one root element")
                stack.append(el)
            elif ctype == RES_XML_END_ELEMENT_TYPE:
                if not stack:
                    raise AxmlError("unbalanced end element")
                el = stack.pop()
                el.end_line, el.end_comment = line, s(comment)
            else:  # CDATA
                d_idx, _v_size, _r0, v_type, v_data = struct.unpack_from("<IHBBI", buf, body)
                if stack:
                    stack[-1].children.append(CData(s(d_idx) or "", v_type, v_data, line, s(comment)))
        else:
            raise AxmlError(f"unsupported chunk type {ctype:#x} at {off:#x}")
        off += size

    if root is None or stack:
        raise AxmlError("binary XML has no complete root element")
    return Document(namespaces=namespaces, root=root, utf8=utf8)


# ---------------------------------------------------------------------------
# Serialising
# ---------------------------------------------------------------------------

class _Pool:
    """Builds a string pool where attribute names with resource ids come first."""

    def __init__(self) -> None:
        self.mapped: list[tuple[str, int]] = []
        self._mapped_idx: dict[tuple[str, int], int] = {}
        self.plain: list[str] = []
        self._plain_idx: dict[str, int] = {}

    def add_mapped(self, text: str, rid: int) -> None:
        key = (text, rid)
        if key not in self._mapped_idx:
            self._mapped_idx[key] = len(self.mapped)
            self.mapped.append(key)

    def add(self, text: str | None) -> None:
        if text is None:
            return
        if text not in self._plain_idx:
            self._plain_idx[text] = -1
            self.plain.append(text)

    def finalize(self) -> None:
        # Plain lookups may reuse a mapped entry with the same text.
        first_mapped: dict[str, int] = {}
        for i, (t, _r) in enumerate(self.mapped):
            first_mapped.setdefault(t, i)
        n = len(self.mapped)
        self.strings = [t for t, _ in self.mapped]
        self._plain_idx = {}
        for t in self.plain:
            if t in first_mapped:
                self._plain_idx[t] = first_mapped[t]
            elif t not in self._plain_idx:
                self._plain_idx[t] = n
                self.strings.append(t)
                n += 1

    def idx(self, text: str | None) -> int:
        return NO_INDEX if text is None else self._plain_idx[text]

    def name_idx(self, text: str, rid: int | None) -> int:
        return self._mapped_idx[(text, rid)] if rid is not None else self._plain_idx[text]


def _encode_pool(strings: list[str], utf8: bool) -> bytes:
    offsets = []
    data = bytearray()
    for st in strings:
        offsets.append(len(data))
        if utf8:
            b = st.encode("utf-8", errors="surrogatepass")
            u16 = len(st.encode("utf-16-le", errors="surrogatepass")) // 2
            for n in (u16, len(b)):
                if n > 0x7FFF:
                    raise AxmlError("string too long for UTF-8 pool")
                data += bytes([0x80 | (n >> 8), n & 0xFF]) if n > 0x7F else bytes([n])
            data += b + b"\x00"
        else:
            b = st.encode("utf-16-le", errors="surrogatepass")
            n = len(b) // 2
            if n > 0x7FFF:
                data += struct.pack("<HH", 0x8000 | (n >> 16), n & 0xFFFF)
            else:
                data += struct.pack("<H", n)
            data += b + b"\x00\x00"
    while len(data) % 4:
        data += b"\x00"
    hsize = 28
    strings_start = hsize + 4 * len(strings)
    size = strings_start + len(data)
    flags = UTF8_FLAG if utf8 else 0
    return (struct.pack("<HHIIIIII", RES_STRING_POOL_TYPE, hsize, size, len(strings), 0, flags,
                        strings_start, 0)
            + struct.pack(f"<{len(strings)}I", *offsets) + bytes(data))


def serialize(doc: Document) -> bytes:
    pool = _Pool()

    def walk(el: Element):
        yield el
        for c in el.children:
            if isinstance(c, Element):
                yield from walk(c)

    elements = list(walk(doc.root))
    for el in elements:
        for a in el.attributes:
            if a.res_id is not None:
                pool.add_mapped(a.name, a.res_id)
    for ns in doc.namespaces:
        pool.add(ns.prefix); pool.add(ns.uri); pool.add(ns.comment)
    for el in elements:
        pool.add(el.ns); pool.add(el.name); pool.add(el.comment); pool.add(el.end_comment)
        for a in el.attributes:
            pool.add(a.ns)
            if a.res_id is None:
                pool.add(a.name)
            pool.add(a.raw)
            if a.type == TYPE_STRING:
                if a.string is None:
                    raise AxmlError(f"string attribute {a.name} has no value")
                pool.add(a.string)
        for c in el.children:
            if isinstance(c, CData):
                pool.add(c.text); pool.add(c.comment)
    pool.finalize()

    chunks = bytearray()
    chunks += _encode_pool(pool.strings, doc.utf8)
    rids = [r for _, r in pool.mapped]
    chunks += struct.pack("<HHI", RES_XML_RESOURCE_MAP_TYPE, 8, 8 + 4 * len(rids))
    chunks += struct.pack(f"<{len(rids)}I", *rids)

    def node(ctype: int, line: int, comment: str | None, body: bytes) -> bytes:
        return struct.pack("<HHIII", ctype, 16, 16 + len(body), line, pool.idx(comment)) + body

    for ns in doc.namespaces:
        chunks += node(RES_XML_START_NAMESPACE_TYPE, ns.line, ns.comment,
                       struct.pack("<II", pool.idx(ns.prefix), pool.idx(ns.uri)))

    def emit(el: Element) -> None:
        id_i = cls_i = sty_i = 0
        attrs = bytearray()
        for i, a in enumerate(el.attributes, 1):
            if a.ns is None:
                if a.name == "id": id_i = i
                elif a.name == "class": cls_i = i
                elif a.name == "style": sty_i = i
            if a.type == TYPE_STRING:
                data = pool.idx(a.string)
                raw = pool.idx(a.raw if a.raw is not None else a.string)
            else:
                data = a.data
                raw = pool.idx(a.raw)
            attrs += struct.pack("<IIIHBBI", pool.idx(a.ns), pool.name_idx(a.name, a.res_id),
                                 raw, 8, 0, a.type, data)
        body = struct.pack("<IIHHHHHH", pool.idx(el.ns), pool.idx(el.name), 20, 20,
                           len(el.attributes), id_i, cls_i, sty_i) + bytes(attrs)
        chunks.extend(node(RES_XML_START_ELEMENT_TYPE, el.line, el.comment, body))
        for c in el.children:
            if isinstance(c, Element):
                emit(c)
            else:
                chunks.extend(node(RES_XML_CDATA_TYPE, c.line, c.comment,
                                   struct.pack("<IHBBI", pool.idx(c.text), 8, 0, c.type, c.data)))
        chunks.extend(node(RES_XML_END_ELEMENT_TYPE, el.end_line or el.line, el.end_comment,
                           struct.pack("<II", pool.idx(el.ns), pool.idx(el.name))))

    emit(doc.root)
    for ns in reversed(doc.namespaces):
        chunks += node(RES_XML_END_NAMESPACE_TYPE, ns.line, ns.comment,
                       struct.pack("<II", pool.idx(ns.prefix), pool.idx(ns.uri)))

    return struct.pack("<HHI", RES_XML_TYPE, 8, 8 + len(chunks)) + bytes(chunks)


def to_text(doc: Document) -> str:
    """Render a readable XML approximation (for reports and debugging only)."""
    prefixes = {ns.uri: ns.prefix for ns in doc.namespaces}
    out: list[str] = []

    def fmt(a: Attribute) -> str:
        p = prefixes.get(a.ns) if a.ns else None
        key = f"{p}:{a.name}" if p else a.name
        if a.type == TYPE_STRING:
            v = a.string
        elif a.type == TYPE_REFERENCE:
            v = f"@0x{a.data:08x}"
        elif a.type == TYPE_INT_BOOLEAN:
            v = "true" if a.data else "false"
        elif a.type == TYPE_INT_HEX:
            v = f"0x{a.data:x}"
        else:
            v = str(a.data if a.data < 0x80000000 else a.data - (1 << 32))
        v = (v or "").replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")
        return f'{key}="{v}"'

    def rec(el: Element, depth: int) -> None:
        pad = "  " * depth
        attrs = " ".join(fmt(a) for a in el.attributes)
        head = f"{pad}<{el.name}{(' ' + attrs) if attrs else ''}"
        kids = list(el.elements())
        if not kids:
            out.append(head + " />")
        else:
            out.append(head + ">")
            for k in kids:
                rec(k, depth + 1)
            out.append(f"{pad}</{el.name}>")

    rec(doc.root, 0)
    return "\n".join(out) + "\n"
