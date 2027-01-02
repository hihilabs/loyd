"""Where you are: solo project, private room, shared room (gui/app.css ".level", app.js levelFor,
the phone's Screen.level). binsky 2027-01-02 asked for a texture or slight colour difference between
the three, and the same day for contrast that is high without being extreme. These hold the look to
that in every theme: the three kinds differ by texture as well as colour, and their words stay readable."""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
THEMES = ("hihi", "teal", "lilac", "seaglass", "paper")


def _css():
    with open(os.path.join(ROOT, "gui", "app.css")) as f:
        return f.read()


def _themes():
    css, out = _css(), {}
    first = re.search(r":root, \[data-theme\] \{(.*?)\}", css, re.S).group(1)
    out["hihi"] = dict(re.findall(r"--([a-z0-9-]+):\s*(#[0-9a-fA-F]{6})", first))
    for name in THEMES[1:]:
        block = re.search(r'\[data-theme="%s"\] \{(.*?)\}' % name, css, re.S).group(1)
        out[name] = dict(re.findall(r"--([a-z0-9-]+):\s*(#[0-9a-fA-F]{6})", block))
    return out


def _rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def _mix(a, b, much):
    """color-mix(in srgb, a much, b), as the strip's fill is made."""
    return tuple(round(x * much + y * (1 - much)) for x, y in zip(_rgb(a) if isinstance(a, str) else a, _rgb(b) if isinstance(b, str) else b))


def _lum(c):
    c = _rgb(c) if isinstance(c, str) else c
    f = lambda v: v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4  # noqa: E731
    r, g, b = (f(v / 255) for v in c)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a, b):
    hi, lo = sorted((_lum(a), _lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_the_three_kinds_use_the_themes_own_colours():
    """No new colour value in any theme: three names, said once, for mint, the accent and the second accent."""
    css = _css()
    assert css.count("--lv-solo: var(--mint); --lv-own: var(--pink); --lv-shared: var(--blue);") == 1
    assert len(re.findall(r"--lv-(?:solo|own|shared):", css)) == 3


def test_each_kind_has_its_own_texture_not_only_a_colour():
    css = _css()
    assert re.search(r"\.level\.own \{ background-image: radial-gradient", css)                # dots
    assert re.search(r"\.level\.shared \{ background-image: repeating-linear-gradient", css)    # stripes
    assert not re.search(r"\.level\.solo \{[^}]*background-image", css)                         # plain
    assert re.search(r"\.mark\.own \{ background-image: radial-gradient", css)
    assert re.search(r"\.mark\.shared \{ background-image: repeating-linear-gradient", css)


def test_the_strip_reads_in_every_theme():
    """The label (the kind's colour on the page colour) is at least 4.5:1; the words beside it 7:1,
    on the tinted strip itself, in case the patch behind them is lost."""
    for name, t in _themes().items():
        for kind in ("mint", "pink", "blue"):
            assert _contrast(t[kind], t["bg"]) >= 4.5, (name, kind, _contrast(t[kind], t["bg"]))
            strip = _mix(t[kind], t["bg"], 0.15)
            assert _contrast(t["text"], strip) >= 7, (name, kind, _contrast(t["text"], strip))


def test_the_three_kinds_are_told_apart_by_colour_too():
    """Slight, but there: no two kinds share a colour in any theme."""
    for name, t in _themes().items():
        assert len({t["mint"], t["pink"], t["blue"]}) == 3, name


def test_the_phone_draws_the_same_three_looks():
    """Screen.level mirrors the window: green plain, accent dotted, second accent striped, from the same palette."""
    with open(os.path.join(ROOT, "deploy", "android", "app", "src", "main", "java", "xyz", "hihilabs", "own", "Screen.java")) as f:
        java = f.read()
    assert "kind == SOLO ? look.good : kind == PRIVATE ? look.accent : look.accent2" in java
    assert "c.drawCircle" in java and "c.drawLine" in java
    with open(os.path.join(ROOT, "deploy", "android", "app", "src", "main", "java", "xyz", "hihilabs", "own", "Look.java")) as f:
        look = f.read().lower()
    for name, t in _themes().items():
        row = re.search(r'new look\("%s".*?\)' % name, look, re.S).group(0)
        for kind in ("mint", "pink", "blue"):
            assert "0xff" + t[kind][1:].lower() in row, (name, kind)


def test_a_room_is_private_until_someone_else_is_in_it():
    """The words come from the count the server gives, in the window's own script."""
    with open(os.path.join(ROOT, "gui", "app.js")) as f:
        js = f.read()
    assert "label: 'Private room', words: 'Only you are in it'" in js
    assert "room.people > 1" in js and "label: 'Shared room'" in js
    assert "label: 'Solo project', words: 'Only you and Loyd'" in js
    # a project kept somewhere else never claims "only you"
    assert "if (p.kind !== 'local') return { kind: 'far', label: 'Project'" in js
