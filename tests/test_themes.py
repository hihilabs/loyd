"""The window's colours (gui/app.css): every theme names the same colours, text stays readable on
every surface, and Loyd's answers sit a little under full brightness in two shades."""
import os
import re

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSS = open(os.path.join(ROOT, "gui", "app.css"), encoding="utf-8").read()
THEMES = {m.group(2) or "hihi": dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})\b", m.group(3)))
          for m in re.finditer(r'^(:root, \[data-theme\]|\[data-theme="(\w+)"\]) \{(.*?)^\}', CSS, re.S | re.M)}
SURFACES = ("bg", "pane", "raise")


def light(colour):
    def part(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (part(int(colour[i:i + 2], 16)) for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    hi, lo = sorted((light(a), light(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_the_five_themes_are_all_there():
    assert set(THEMES) == {"hihi", "teal", "lilac", "seaglass", "paper"}


@pytest.mark.parametrize("name", sorted(THEMES))
def test_every_theme_names_the_same_colours(name):
    assert set(THEMES[name]) == set(THEMES["hihi"])


@pytest.mark.parametrize("name", sorted(THEMES))
def test_text_reads_on_every_surface(name):
    t = THEMES[name]
    for ink in ("text", "out", "read", "read2"):
        for surface in SURFACES:
            assert contrast(t[ink], t[surface]) >= 4.5, (name, ink, surface)


@pytest.mark.parametrize("name", sorted(THEMES))
def test_answers_are_strong_but_not_glaring(name):
    """Both reading shades: 7:1 or better everywhere (the band under every other paragraph is
    --pane), yet clearly under the full --text on the page."""
    t = THEMES[name]
    for ink in ("read", "read2"):
        for surface in SURFACES:
            assert contrast(t[ink], t[surface]) >= 7, (name, ink, surface)
        assert contrast(t[ink], t["bg"]) <= contrast(t["text"], t["bg"]) - 2, (name, ink)
    assert t["read"] != t["read2"]


def test_answers_use_the_two_shades():
    assert re.search(r"\.row\.ans \{[^}]*color: var\(--read\)", CSS)
    assert re.search(r"\.row\.ans > \.alt \{[^}]*color: var\(--read2\)[^}]*background: var\(--pane\)", CSS)
    js = open(os.path.join(ROOT, "gui", "app.js"), encoding="utf-8").read()
    assert "class: 'alt'" in js[js.index("function prose("):js.index("function busy(")]
