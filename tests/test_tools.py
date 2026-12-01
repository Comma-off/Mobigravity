# SPDX-License-Identifier: LGPL-3.0-or-later
import pytest

from mobigravity import tools
from mobigravity.errors import MobiGravityError


def test_placeholder_pin_refused(monkeypatch, tmp_path):
    monkeypatch.setattr(tools, "find_apktool", lambda: None)
    monkeypatch.setenv("MOBIGRAVITY_CACHE_DIR", str(tmp_path))
    with pytest.raises(MobiGravityError, match="pinned hash is not set"):
        tools.ensure_apktool(allow_download=True)


def test_missing_tool_without_download(monkeypatch):
    monkeypatch.setattr(tools, "find_apktool", lambda: None)
    monkeypatch.setitem(tools.TOOL_PINS, "apktool",
                        tools.ToolPin("x", "https://example/x.jar", "ab" * 32, "x.jar"))
    with pytest.raises(MobiGravityError, match="was not found") as e:
        tools.ensure_apktool(allow_download=False)
    assert "--download-tools" in e.value.hint


def test_cache_dir_env(monkeypatch, tmp_path):
    monkeypatch.setenv("MOBIGRAVITY_CACHE_DIR", str(tmp_path / "c"))
    assert tools.cache_dir() == tmp_path / "c"


def test_hash_mismatch_refused(monkeypatch, tmp_path):
    monkeypatch.setattr(tools, "find_apktool", lambda: None)
    monkeypatch.setattr(tools.shutil, "which", lambda n: "/usr/bin/java" if n == "java" else None)
    monkeypatch.setitem(tools.TOOL_PINS, "apktool",
                        tools.ToolPin("x", "https://example/x.jar", "ab" * 32, "x.jar"))
    monkeypatch.setenv("MOBIGRAVITY_CACHE_DIR", str(tmp_path))

    def fake_urlopen(url, timeout=0):
        import io
        class R(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *a): return False
        return R(b"not the real jar")
    monkeypatch.setattr(tools.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(MobiGravityError, match="does not match the pin"):
        tools.ensure_apktool(allow_download=True)
    assert not (tmp_path / "x.jar").exists()
