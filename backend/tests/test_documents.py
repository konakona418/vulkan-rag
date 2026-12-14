from app.documents import parse_html
from app.retrieval import select_profile


def test_rendered_structure_preserves_code_table_definition_and_vuid(tmp_path):
    path = tmp_path / "doc.html"
    path.write_text("""<div id="content"><div class="sect1"><h2 id="sync">Synchronization</h2>
    <div class="sectionbody"><p>Use vkCmdPipelineBarrier2.</p>
    <pre>vkCmdPipelineBarrier2(cmd, &amp;dep);\n// next line</pre>
    <table><tr><th>Stage</th><th>Access</th></tr><tr><td>copy</td><td>write</td></tr></table>
    <dl><dt>Term</dt><dd><p>Definition</p></dd></dl>
    <ul><li><p><a id="VUID-vkCmdPipelineBarrier2-commandBuffer-recording"></a>must be recording</p></li></ul>
    </div></div></div>""")
    chunks = parse_html(
        path,
        source="spec",
        commit="a" * 40,
        profile="core",
        conditions={"version": "1.3"},
        anchors={"sync": "chapters/synchronization.adoc"},
        include_rich_text=True,
    )
    assert "<table>" in chunks[0]["metadata"]["rich_html"]
    assert "<pre>" in chunks[0]["metadata"]["rich_html"]
    assert "<dl>" in chunks[0]["metadata"]["rich_html"]
    assert len(chunks) == 1
    chunk = chunks[0]
    assert "vkCmdPipelineBarrier2(cmd, &dep);\n// next line" in chunk["text"]
    assert "Stage | Access\ncopy | write" in chunk["text"]
    assert "Term\nDefinition" in chunk["text"]
    assert chunk["text"].count("must be recording") == 1
    assert "VUID-vkCmdPipelineBarrier2-commandBuffer-recording" in chunk["metadata"]["identifiers"]
    assert chunk["metadata"]["path"] == "chapters/synchronization.adoc"


def test_unresolved_includes_fail_closed(tmp_path):
    import pytest

    path = tmp_path / "bad.html"
    path.write_text('<div id="content"><p>Unresolved directive in source</p></div>')
    with pytest.raises(ValueError, match="Unresolved"):
        parse_html(path, source="spec", commit="a", profile="p", conditions={}, anchors={})


def test_highlighted_code_preserves_spacing_and_identifiers_do_not_leak_between_fragments(tmp_path):
    path = tmp_path / "code.html"
    path.write_text(
        '<div id="content"><div class="sect1"><h2 id="s">S</h2><pre><span>int</span> x = 1;\n  foo();</pre><p>'
        + "ordinary text " * 500
        + "</p><p>VUID-vkDestroyBuffer-buffer-00922</p></div></div>"
    )
    chunks = parse_html(path, source="spec", commit="a", profile="p", conditions={}, anchors={})
    assert "int x = 1;\n  foo();" in chunks[0]["text"]
    assert "VUID-vkDestroyBuffer-buffer-00922" not in chunks[0]["metadata"]["identifiers"]
    assert "VUID-vkDestroyBuffer-buffer-00922" in chunks[-1]["metadata"]["identifiers"]


def test_profiles_do_not_silently_substitute_versions_or_extensions():
    import pytest

    from app.retrieval import KnowledgeError

    profile = {"id": "p", "version": "1.4", "extensions": []}
    manifest = {"profiles": [profile], "default_profile": "p"}
    assert select_profile(manifest, "", []) == profile
    assert select_profile(manifest, "1.4", []) == profile
    for version, extensions in [
        ("1.2", []),
        ("1.4", ["VK_KHR_synchronization2"]),
        ("", ["VK_KHR_surface"]),
    ]:
        with pytest.raises(KnowledgeError):
            select_profile(manifest, version, extensions)
