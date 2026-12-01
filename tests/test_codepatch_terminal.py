# SPDX-License-Identifier: LGPL-3.0-or-later
"""Unit tests for the terminal code patch's smali transformation.

These test the text-level rewrite on a synthetic decoded tree that mirrors the real app's
structure (an obfuscated manager class with the two guarded-provider methods, and a status
class). They do not run apktool; the decode/rebuild round-trip is covered in CI.
"""

from __future__ import annotations

import textwrap

import pytest

from mobigravity import smali
from mobigravity.codepatch import CodePatchContext, UserInitiatedTerminalPatch
from mobigravity.errors import PatchError

# Mirrors dcu: one class with the VM-status method (getVmStatus) and the port-forward toggle.
MANAGER = textwrap.dedent("""\
    .class public final Ldcu;
    .super Ljava/lang/Object;

    .method public final c()V
        .locals 6
        const-string v2, "setAutoPortForwardEnabled"
        const-string v3, "is_auto_port_forward_enabled"
        invoke-virtual {v5, v2, v3}, Landroid/content/ContentResolver;->call(...)V
        return-void
    .end method

    .method public final e()Ldcv;
        .locals 8
        const-string v3, "getVmStatus"
        invoke-virtual {v8}, Landroid/content/ContentResolver;->call(...)Landroid/os/Bundle;
        const/4 v1, 0x0
        return-object v1
    .end method

    .method public final d(Ldig;)Ljava/lang/AutoCloseable;
        .locals 4
        sget-object v2, Ldcq;->a:Landroid/net/Uri;
        const/4 v3, 0x0
        invoke-virtual {v0, v2, v3, v1}, Landroid/content/ContentResolver;->registerContentObserver(Landroid/net/Uri;ZLandroid/database/ContentObserver;)V
        invoke-virtual {p0}, Ldcu;->e()Ldcv;
        move-result-object v0
        return-object v5
    .end method
    """)

STATUS = textwrap.dedent("""\
    .class public final Ldcv;
    .super Ljava/lang/Object;

    .method public constructor <init>(ZZZZ)V
        .locals 0
        invoke-direct {v0}, Ljava/lang/Object;-><init>()V
        return-void
    .end method
    """)


def _tree(tmp_path, manager=MANAGER, status=STATUS):
    # apktool lays a class 'Lfoo;' out at smali/foo.smali (path mirrors the descriptor).
    d = tmp_path / "smali"
    d.mkdir(parents=True)
    (d / "dcu.smali").write_text(manager)
    if status is not None:
        (d / "dcv.smali").write_text(status)
    return tmp_path


def test_patch_rewrites_both_methods(tmp_path):
    proj = _tree(tmp_path)
    res = UserInitiatedTerminalPatch().apply(
        CodePatchContext("a", "b"), proj)
    assert len(res.changes) == 3 and not res.warnings
    text = (proj / "smali" / "dcu.smali").read_text()
    # the observer registration is gone, but the method and its e() push remain
    assert "registerContentObserver" not in text
    assert "Ldcu;->e()Ldcv;" in text

    # e() now constructs and returns a Ldcv; and no longer calls the provider
    e = smali.method_containing_constant  # noqa
    assert "new-instance v0, Ldcv;" in text
    assert "invoke-direct {v0, v1, v2, v3, v4}, Ldcv;-><init>(ZZZZ)V" in text
    assert "getVmStatus" not in text            # anchor const removed with the old body
    assert "setAutoPortForwardEnabled" not in text
    # c() is now a bare return-void
    spans = smali.iter_methods(text)
    cbody = text.splitlines()[spans[0].start:spans[0].end + 1]
    assert any("return-void" in ln for ln in cbody)
    assert all("ContentResolver" not in ln for ln in cbody)
    # still assembles structurally: balanced method/end-method
    assert text.count(".method") == text.count(".end method") == 3


def test_missing_status_constructor_refuses(tmp_path):
    # status class without the (ZZZZ)V constructor
    bad = STATUS.replace("(ZZZZ)V", "(ZZZ)V")
    proj = _tree(tmp_path, status=bad)
    with pytest.raises(PatchError, match="no .ZZZZ.V constructor"):
        UserInitiatedTerminalPatch().apply(CodePatchContext("a", "b"), proj)


def test_missing_anchor_refuses(tmp_path):
    manager = MANAGER.replace("getVmStatus", "somethingElse")
    proj = _tree(tmp_path, manager=manager)
    with pytest.raises(PatchError, match="cannot locate the VM-status method"):
        UserInitiatedTerminalPatch().apply(CodePatchContext("a", "b"), proj)


def test_derives_obfuscated_status_class_name(tmp_path):
    # If R8 named the status class differently, the patch follows the return type.
    manager = MANAGER.replace("Ldcv;", "Lzz9;")
    status = STATUS.replace("Ldcv;", "Lzz9;")
    d = tmp_path / "smali"
    d.mkdir(parents=True)
    (d / "dcu.smali").write_text(manager)
    (d / "zz9.smali").write_text(status)
    UserInitiatedTerminalPatch().apply(CodePatchContext("a", "b"), tmp_path)
    text = (d / "dcu.smali").read_text()
    assert "new-instance v0, Lzz9;" in text
