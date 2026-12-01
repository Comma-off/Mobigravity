# SPDX-License-Identifier: LGPL-3.0-or-later
import textwrap

import pytest

from mobigravity import smali

SAMPLE = textwrap.dedent("""\
    .class public Ldcq;
    .super Ljava/lang/Object;

    .method static constructor <clinit>()V
        .locals 2
        const-string v0, "content://com.android.virtualization.terminal.provider/vm_status"
        invoke-static {v0}, Landroid/net/Uri;->parse(Ljava/lang/String;)Landroid/net/Uri;
        move-result-object v0
        sput-object v0, Ldcq;->a:Landroid/net/Uri;
        return-void
    .end method

    .method public other()V
        .locals 1
        const-string v0, "unrelated"
        return-void
    .end method
    """)


def test_iter_methods_finds_both():
    spans = smali.iter_methods(SAMPLE)
    assert len(spans) == 2
    assert spans[0].signature.startswith(".method static constructor <clinit>")


def test_method_containing_constant():
    span = smali.method_containing_constant(
        SAMPLE, "content://com.android.virtualization.terminal.provider/vm_status")
    assert span is not None
    assert "<clinit>" in span.signature


def test_missing_constant_returns_none():
    assert smali.method_containing_constant(SAMPLE, "nope://absent") is None


def test_ambiguous_constant_raises():
    dup = SAMPLE + textwrap.dedent("""\
        .method public again()V
            .locals 1
            const-string v0, "unrelated"
            return-void
        .end method
        """)
    with pytest.raises(ValueError, match="ambiguous"):
        smali.method_containing_constant(dup, "unrelated")


def test_unique_method_for_constant_on_tree(tmp_path):
    d = tmp_path / "smali" / "x"
    d.mkdir(parents=True)
    (d / "dcq.smali").write_text(SAMPLE)
    (d / "other.smali").write_text(".class La;\n.method m()V\n.end method\n")
    p, span = smali.unique_method_for_constant(
        tmp_path, "content://com.android.virtualization.terminal.provider/vm_status")
    assert p.name == "dcq.smali"
    assert "<clinit>" in span.signature


def test_unique_method_absent_raises(tmp_path):
    (tmp_path / "smali").mkdir(parents=True)
    with pytest.raises(ValueError, match="found 0"):
        smali.unique_method_for_constant(tmp_path, "absent")


def test_smali_dirs_order(tmp_path):
    for n in ("smali", "smali_classes2", "smali_classes3"):
        (tmp_path / n).mkdir()
    dirs = [d.name for d in smali.smali_dirs(tmp_path)]
    assert dirs == ["smali", "smali_classes2", "smali_classes3"]
