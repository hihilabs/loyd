"""Profiles (LOYD_PROFILE): settings become env defaults, hand-set variables win,
the tool menu is trimmed and capped, and local-only never touches the cloud."""
import importlib
import json
import os

import pytest

import brain
import profiles

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def write(tmp_path, name, data):
    (tmp_path / f"{name}.json").write_text(data if isinstance(data, str) else json.dumps(data))
    return str(tmp_path)


def test_load_maps_keys_to_env_vars(tmp_path):
    d = write(tmp_path, "field", {"description": "x", "kits": ["ops", " netdiag "], "brain_policy": "local-first",
                                  "mode": "readonly", "model": "small:3b", "ollama_url": "http://10.0.0.5:11434",
                                  "tools": ["search_kb"], "max_tools": 12})
    assert profiles.load("field", d) == {
        "LOYD_KITS": "ops,netdiag", "LOYD_BRAIN_POLICY": "local-first", "LOYD_MODE": "readonly",
        "OLLAMA_AI_MODEL": "small:3b", "OLLAMA_URL": "http://10.0.0.5:11434",
        "LOYD_TOOLS": "search_kb", "LOYD_MAX_TOOLS": "12"}


@pytest.mark.parametrize("name,data,msg", [
    ("../etc", {}, "must match"),
    ("missing", None, "not found"),
    ("bad", "{nope", "not valid JSON"),
    ("bad", "[1]", "is a JSON object"),
    ("bad", {"kit": ["ops"]}, "unknown key 'kit'"),
    ("bad", {"kits": "ops"}, "'kits' must be a list"),
    ("bad", {"max_tools": 0}, "'max_tools' must be a whole number"),
    ("bad", {"max_tools": True}, "'max_tools' must be a whole number"),
    ("bad", {"model": 7}, "'model' must be text"),
])
def test_load_rejects(tmp_path, name, data, msg):
    if data is not None:
        write(tmp_path, "bad", data)
    with pytest.raises(profiles.ProfileError, match=msg):
        profiles.load(name, str(tmp_path))


def test_apply_fills_defaults_and_hand_set_variables_win(tmp_path):
    d = write(tmp_path, "p", {"kits": ["ops"], "mode": "readonly", "model": "small:3b"})
    env = {"LOYD_PROFILE": "p", "LOYD_PROFILES_DIR": d, "LOYD_MODE": "operator"}
    assert profiles.apply(env) == "p"
    assert env["LOYD_KITS"] == "ops" and env["OLLAMA_AI_MODEL"] == "small:3b"
    assert env["LOYD_MODE"] == "operator"                               # set by hand: untouched


def test_apply_without_a_profile_changes_nothing():
    env = {"X": "1"}
    assert profiles.apply(env) == "" and env == {"X": "1"}


def test_apply_stops_on_a_bad_profile(tmp_path):
    with pytest.raises(SystemExit, match="LOYD_PROFILE: profile 'nope' not found"):
        profiles.apply({"LOYD_PROFILE": "nope", "LOYD_PROFILES_DIR": str(tmp_path)})


def _schemas(*names):
    return [{"type": "function", "function": {"name": n}} for n in names]


def test_trim_menu():
    menu = _schemas("run_shell", "read_file", "search_kb", "ops_memory", "ops_containers")
    kit = {"ops_memory", "ops_containers"}
    kept, hidden = profiles.trim_menu(menu, kit, {})
    assert kept == menu and hidden == []                                # nothing set: everything stays
    kept, hidden = profiles.trim_menu(menu, kit, {"LOYD_TOOLS": "search_kb, read_file"})
    assert [s["function"]["name"] for s in kept] == ["read_file", "search_kb", "ops_memory", "ops_containers"]
    assert hidden == ["run_shell"]                                      # kit tools always stay
    with pytest.raises(profiles.ProfileError, match="unknown core tool.*serch_kb"):
        profiles.trim_menu(menu, kit, {"LOYD_TOOLS": "serch_kb"})
    with pytest.raises(profiles.ProfileError, match="unknown core tool.*ops_memory"):
        profiles.trim_menu(menu, kit, {"LOYD_TOOLS": "ops_memory"})     # kit tools aren't listed here
    with pytest.raises(profiles.ProfileError, match="has 4 tools but LOYD_MAX_TOOLS is 3"):
        profiles.trim_menu(menu, kit, {"LOYD_TOOLS": "search_kb,read_file", "LOYD_MAX_TOOLS": "3"})
    assert len(profiles.trim_menu(menu, kit, {"LOYD_MAX_TOOLS": "5"})[0]) == 5
    with pytest.raises(profiles.ProfileError, match="whole number"):
        profiles.trim_menu(menu, kit, {"LOYD_MAX_TOOLS": "many"})


def test_shipped_profiles_load_and_name_nothing_local():
    d = os.path.join(ROOT, "profiles")
    names = sorted(f[:-5] for f in os.listdir(d) if f.endswith(".json"))
    assert "pocket" in names
    for n in names:
        settings = profiles.load(n, d)
        assert settings
        text = open(os.path.join(d, f"{n}.json")).read().lower()
        for word in ("tokyo7", "hihilabs", "camagent", "192.168.", "100.94."):
            assert word not in text, (n, word)
        for kit in settings.get("LOYD_KITS", "").split(","):
            assert not kit or os.path.exists(os.path.join(ROOT, "kits", f"{kit}.json")), kit


@pytest.fixture()
def pocket(monkeypatch):
    """tools and cli reloaded under LOYD_PROFILE=pocket; restored afterwards."""
    import cli
    import tools
    for var in ("LOYD_KITS", "LOYD_BRAIN_POLICY", "LOYD_MODE", "LOYD_TOOLS", "LOYD_MAX_TOOLS"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("LOYD_PROFILE", "pocket")
    monkeypatch.delenv("LOYD_PROFILES_DIR", raising=False)
    profiles.apply()                 # what cli does first on a real start, before tools is imported
    importlib.reload(tools)
    importlib.reload(cli)
    yield cli, tools
    monkeypatch.undo()
    for var in ("LOYD_PROFILE", "LOYD_KITS", "LOYD_BRAIN_POLICY", "LOYD_MODE", "LOYD_TOOLS", "LOYD_MAX_TOOLS"):
        os.environ.pop(var, None)                                       # apply() wrote defaults straight into os.environ
    importlib.reload(tools)
    importlib.reload(cli)


def test_pocket_profile_end_to_end(pocket, capsys):
    cli, tools = pocket
    assert cli.PROFILE == "pocket"
    names = [s["function"]["name"] for s in tools.TOOL_SCHEMAS]
    assert len(names) <= 20 and "search_kb" in names and "netdiag_triage" in names and "ops_memory" in names
    assert "run_shell" not in names and not (tools.WRITE_TOOLS & set(names))     # read-only menu
    assert tools.mode() == "readonly" and brain.policy() == ("local-only", None)
    assert tools.execute_tool("run_shell", {"command": "ls"}).startswith("DENIED: 'run_shell' is not on this profile")
    assert tools.execute_tool("write_file", {"path": "/x", "content": ""}).startswith("DENIED")
    assert "kb/" in tools.execute_tool("search_kb", {"query": "pocket profile"})     # a kept tool still runs


def test_local_only_never_tries_the_cloud(pocket, monkeypatch, capsys):
    cli, _ = pocket
    sess = cli.Session("small", "http://127.0.0.1:9", "claude-test", 4)
    asked = []
    monkeypatch.setattr(sess, "ask_local", lambda q: asked.append(q))
    monkeypatch.setattr(sess, "ask_claude", lambda q: pytest.fail("tried the cloud"))
    sess.ask("is the disk full?")
    assert asked == ["is the disk full?"]
    cli.handle_slash("/claude why?", sess)
    assert "local-only" in capsys.readouterr().out


def test_an_over_full_menu_refuses_to_start(monkeypatch):
    import tools
    monkeypatch.setenv("LOYD_MAX_TOOLS", "3")
    with pytest.raises(SystemExit, match="Loyd tool menu: the tool menu has"):
        importlib.reload(tools)
    monkeypatch.delenv("LOYD_MAX_TOOLS")
    importlib.reload(tools)


def test_plan_local_only():
    assert brain.plan("local-only", "q", lambda m: pytest.fail("asked the classifier")) == \
        ("local-only", "policy local-only")
