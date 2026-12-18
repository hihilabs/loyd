"""Knowledge base search: ranking, scoping, path safety."""
import kb
import tools


def test_finds_the_right_section():
    out = kb.search_kb("gpu1 vision worker port 11435")
    first = out.split("\n", 1)[0]
    assert "kb/tokyo7.md" in first


def test_outage_runbook_for_dns():
    hits = kb.search("DNS failing 1.1.1.1 answers")
    assert hits and hits[0][1] == "kb/runbooks/outage.md"


def test_repo_docs_are_searchable():
    assert any(h[1] == "MCP.md" for h in kb.search("OAuth refresh token read-only checkbox", 10))


def test_no_match_and_empty():
    assert kb.search_kb("zzqqxxnonexistent").startswith("No notes match")
    assert kb.search("") == []


def test_read_kb_only_known_notes():
    assert "Runbook: something is out" in kb.read_kb("kb/runbooks/outage.md")
    for bad in ("../tools.py", "/etc/passwd", "kb/../../etc/passwd"):
        assert kb.read_kb(bad).startswith("ERROR")


def test_extra_dirs(monkeypatch, tmp_path):
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "router.md").write_text("# Router\nThe router is a GL.iNet Flint with AdGuard.\n")
    monkeypatch.setenv("LOYD_KB_DIRS", str(tmp_path / "notes"))
    assert kb.search("adguard flint")[0][1] == "notes/router.md"


def test_registered_as_read_only_tools():
    names = [s["function"]["name"] for s in tools.TOOL_SCHEMAS]
    assert "search_kb" in names and "search_kb" not in tools.WRITE_TOOLS
    assert "Runbook" in tools.execute_tool("read_kb", {"name": "kb/runbooks/outage.md"}, readonly=True)


def test_notes_carry_a_source_tag():
    import os
    for name, path in kb._files().items():
        if name.startswith("kb/"):
            assert open(path).readline().startswith("<!-- source:"), name


# ── shelves and breadcrumbs (crate labels, stage 1) ──
def test_results_carry_the_whole_path():
    first = kb.search_kb("DNS failing 1.1.1.1 answers").split("\n", 1)[0]
    assert first.startswith("## kb/runbooks/outage.md › Runbook: something is out › STOP at 3: DNS failing")


def test_trail_follows_heading_levels(tmp_path):
    p = tmp_path / "n.md"
    p.write_text("<!-- source: human -->\n# Top\nintro\n## A\na text\n### A1\ndeep\n## B\nb text\n")
    assert kb._sections(str(p)) == [([], "Top", "intro\n"), (["Top"], "A", "a text\n"),
                                    (["Top", "A"], "A1", "deep\n"), (["Top"], "B", "b text\n")]


def test_a_hash_line_in_a_code_fence_is_not_a_heading(tmp_path):
    p = tmp_path / "n.md"
    p.write_text("# Install\n```bash\n# on the host\nrun it\n```\nafter\n- a ```bash …``` one-liner in prose\n## Next\nmore\n")
    secs = kb._sections(str(p))
    assert [s[1] for s in secs] == ["Install", "Next"] and "# on the host" in secs[0][2]
    assert ("MCP.md", "on the MCP host") not in kb.section_names()


def test_shelves_and_their_labels():
    sh = kb.shelves()
    assert list(sh) == ["docs", "kb", "kb/runbooks"]
    assert all(label for label, _ in sh.values())                       # every shipped shelf is labelled
    assert sh["kb/runbooks"][1] == 2 and "procedures" in sh["kb/runbooks"][0]
    assert kb.shelf_of("MCP.md") == kb.shelf_of("audits/README.md") == "docs"
    assert "_shelf.txt" not in " ".join(kb._files())                    # a label is not a note


def test_shelf_keeps_a_search_to_one_shelf():
    assert {kb.shelf_of(h[1]) for h in kb.search("deploy", 10, shelf="kb/runbooks")} == {"kb/runbooks"}
    assert {kb.shelf_of(h[1]) for h in kb.search("deploy", 10, shelf="docs")} == {"docs"}
    both = {kb.shelf_of(h[1]) for h in kb.search("dns", 10, shelf="/KB/")}          # sub-shelves included
    assert both == {"kb", "kb/runbooks"}
    assert kb.search("deploy", 10, shelf="nope") == []


def test_a_shelf_does_not_change_a_sections_score():
    everything = {(h[1], h[2]): h[0] for h in kb.search("deploy rollback", 10)}
    for h in kb.search("deploy rollback", 10, shelf="kb/runbooks"):
        assert everything[(h[1], h[2])] == h[0]


def test_unknown_shelf_and_no_match_list_the_shelves():
    out = kb.search_kb("dns", shelf="nope")
    assert out.startswith("ERROR: no shelf 'nope'") and "- kb/runbooks (2 notes)" in out
    assert "- docs (" in kb.search_kb("zzqqxxnonexistent")
    assert "leave shelf out" in kb.search_kb("zzqqxxnonexistent", shelf="kb")
    assert "kb/runbooks" in tools.execute_tool("search_kb", {"query": "dns failing", "shelf": "kb/runbooks"}, readonly=True)
    assert kb.search_kb("dns", limit="lots").startswith("## ")


def test_extra_dir_is_its_own_shelf(monkeypatch, tmp_path):
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "router.md").write_text("# Router\nThe router is a GL.iNet Flint with AdGuard.\n")
    (tmp_path / "notes" / "_shelf.txt").write_text("House network gear.\n")
    monkeypatch.setenv("LOYD_KB_DIRS", str(tmp_path / "notes"))
    assert kb.shelves()["notes"] == ("House network gear.", 1)
    assert kb.search("adguard flint", shelf="notes")[0][1] == "notes/router.md"
