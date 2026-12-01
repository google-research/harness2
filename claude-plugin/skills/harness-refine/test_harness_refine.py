import harness_refine as h, pytest

def test_edits_allowlist():
    base = {"CLAUDE.md": "a"}
    assert h.apply_edits(base, {".claude/skills/x/SKILL.md": "s", "CLAUDE.md": None}) == {".claude/skills/x/SKILL.md": "s"}
    assert base == {"CLAUDE.md": "a"}
    for bad in (".claude/settings.json", "../CLAUDE.md", ".claude/skills/../../x.md", "hooks.sh"):
        with pytest.raises(ValueError):
            h.apply_edits(base, {bad: "x"})

def test_extract_json_and_render():
    assert h.extract_json('ok ```{"a":1}```') == {"a": 1}
    s = '{"type":"assistant","message":{"content":[{"type":"tool_use","name":"Bash","input":{"command":"ls"}}]}}\n{"type":"result","result":"done","num_turns":1}'
    assert "[ACTION] Bash" in h.render(s) and "[FINAL] done" in h.render(s)
