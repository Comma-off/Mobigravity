# SPDX-License-Identifier: LGPL-3.0-or-later
"""Pure helpers for locating code in an apktool-decoded smali tree.

These do text-level work on ``.smali`` files and have no external dependencies, so they are
unit-tested directly. The actual decode/rebuild is orchestrated in :mod:`mobigravity.codepatch`.

Because the app is R8-obfuscated, patches never anchor on class or method names (those change
every build). They anchor on **string constants**, which R8 keeps verbatim, and locate the
enclosing method from there. A patch that cannot find its anchor must fail loudly rather than
edit the wrong place.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

_METHOD_START = re.compile(r"^\s*\.method\b")
_METHOD_END = re.compile(r"^\s*\.end method\b")


@dataclass
class MethodSpan:
    file: Path
    start: int          # line index of .method
    end: int            # line index of .end method (inclusive)
    signature: str      # the .method line, trimmed


def smali_dirs(project_dir: Path) -> list[Path]:
    """Return the smali_classes* directories apktool produced, in load order."""
    out = [project_dir / "smali"]
    i = 2
    while (project_dir / f"smali_classes{i}").is_dir():
        out.append(project_dir / f"smali_classes{i}")
        i += 1
    return [d for d in out if d.is_dir()]


def files_containing(project_dir: Path, needle: str) -> list[Path]:
    """Every .smali file whose text contains `needle` (a raw substring)."""
    hits = []
    for d in smali_dirs(project_dir):
        for p in d.rglob("*.smali"):
            try:
                if needle in p.read_text(encoding="utf-8", errors="surrogatepass"):
                    hits.append(p)
            except OSError:
                continue
    return sorted(hits)


def iter_methods(text: str) -> list[MethodSpan]:
    """Spans of every method in one .smali file's text (file field left unset)."""
    lines = text.splitlines()
    spans, start = [], None
    for i, ln in enumerate(lines):
        if _METHOD_START.match(ln):
            start = i
        elif _METHOD_END.match(ln) and start is not None:
            spans.append(MethodSpan(Path(), start, i, lines[start].strip()))
            start = None
    return spans


def method_containing_constant(text: str, const: str) -> MethodSpan | None:
    """The method whose body references the string literal `const` (exact `const-string` value).

    Matches ``const-string[/jumbo] vN, "<const>"``; returns None if the literal is absent or
    appears outside any method. Raises if it appears in more than one method (ambiguous anchor).
    """
    literal = f'"{const}"'
    lines = text.splitlines()
    found: list[MethodSpan] = []
    for span in iter_methods(text):
        body = lines[span.start:span.end + 1]
        if any("const-string" in ln and literal in ln for ln in body):
            found.append(span)
    if len(found) > 1:
        raise ValueError(f"string {const!r} occurs in {len(found)} methods; anchor is ambiguous")
    return found[0] if found else None


def method_with_substring(text: str, substring: str) -> MethodSpan | None:
    """The single method whose body contains `substring` (anywhere, not just const-string).

    Raises if more than one method matches, so a surgical edit never hits the wrong method.
    """
    lines = text.splitlines()
    found: list[MethodSpan] = []
    for span in iter_methods(text):
        if any(substring in ln for ln in lines[span.start:span.end + 1]):
            found.append(span)
    if len(found) > 1:
        raise ValueError(f"{substring!r} occurs in {len(found)} methods; anchor is ambiguous")
    return found[0] if found else None


def remove_lines_in_method(text: str, span: MethodSpan, substring: str) -> tuple[str, int]:
    """Delete every line within `span` that contains `substring`. Returns (new_text, removed).

    Only safe for standalone instructions (no move-result/branch target on the removed line).
    """
    lines = text.splitlines(keepends=True)
    removed = 0
    out = []
    for i, ln in enumerate(lines):
        if span.start <= i <= span.end and substring in ln and not ln.lstrip().startswith("."):
            removed += 1
            continue
        out.append(ln)
    return "".join(out), removed


def method_return_type(signature: str) -> str:
    """The return type descriptor from a ``.method`` signature line, e.g. 'Ldcv;' or 'V'."""
    m = re.search(r"\)([^\s]+)\s*$", signature)
    if not m:
        raise ValueError(f"cannot read return type from: {signature!r}")
    return m.group(1)


def class_file(project_dir: Path, descriptor: str) -> Path | None:
    """The .smali file for a class descriptor ('Lfoo/Bar;'), or None if absent."""
    if not (descriptor.startswith("L") and descriptor.endswith(";")):
        return None
    rel = descriptor[1:-1] + ".smali"
    for d in smali_dirs(project_dir):
        p = d / rel
        if p.is_file():
            return p
    return None


def has_constructor(project_dir: Path, class_descriptor: str, ctor_descriptor: str) -> bool:
    """Whether a class declares ``<init>`` with the given parameter descriptor, e.g. '(ZZZZ)V'."""
    p = class_file(project_dir, class_descriptor)
    if p is None:
        return False
    text = p.read_text(encoding="utf-8", errors="surrogatepass")
    needle = f"<init>{ctor_descriptor}"
    return any(".method" in ln and needle in ln for ln in text.splitlines())


def replace_method_body(text: str, span: MethodSpan, locals_count: int,
                        body_lines: list[str]) -> str:
    """Return `text` with the body of the method at `span` replaced.

    The ``.method`` signature line and ``.end method`` are kept verbatim; everything between
    them becomes ``.locals <n>`` followed by `body_lines`. Registers/annotations in the old
    body are discarded, so the new body must be self-contained.
    """
    lines = text.splitlines(keepends=True)
    nl = "\n"
    if lines and lines[span.start].endswith("\r\n"):
        nl = "\r\n"
    indent = "    "
    new = [lines[span.start].rstrip("\r\n") + nl,
           f"{indent}.locals {locals_count}{nl}"]
    new += [f"{indent}{b.rstrip()}{nl}" for b in body_lines]
    new += [lines[span.end].rstrip("\r\n") + nl]
    out = lines[:span.start] + new + lines[span.end + 1:]
    return "".join(out)


def unique_method_for_constant(project_dir: Path, const: str) -> tuple[Path, MethodSpan]:
    """Find the single method across the whole tree that references `const`.

    Raises ValueError unless exactly one method in one file matches, so a patch can never
    silently edit the wrong location.
    """
    candidates: list[tuple[Path, MethodSpan]] = []
    for p in files_containing(project_dir, f'"{const}"'):
        text = p.read_text(encoding="utf-8", errors="surrogatepass")
        span = method_containing_constant(text, const)
        if span is not None:
            candidates.append((p, MethodSpan(p, span.start, span.end, span.signature)))
    if len(candidates) != 1:
        raise ValueError(
            f"expected exactly one method referencing {const!r}, found {len(candidates)}")
    return candidates[0]
