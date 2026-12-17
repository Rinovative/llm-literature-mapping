"""Tests of the typographic cleaning of source titles and author names on real OpenAlex cases.

Responsibilities:
  - Check each title rule once: entities (nested ones too) and HTML/MathML tags (one with a quoted `>` in an attribute,
    `<inf>`, `<p>`, unprefixed MathML, a self-closing tag and `<br>`), a MathML annotation dropped with its content, NFC
    and whitespace, U+2010, `--`, a one-sided dash space, curly quotes; and idempotence
  - Check that no literal text goes: a dash spaced on both sides, an inequality that is no markup or only resembles a tag
    (escaped too), and a tag without its pair stay, and a closing tag pairs with the nearest opening tag
  - Check the name cleaning once, with a nested entity, and its idempotence

Design principles:
  - Non-ASCII characters are written by their Unicode names, so the expected texts are unambiguous

This module does NOT:
  - Test where the cleaned values are used (test_sources_identify)
"""

import pytest

from src.sources import sources_typography as typography

EN_DASH = "\N{EN DASH}"
CASES = [
    ("Mori--Zwanzig formalism", f"Mori{EN_DASH}Zwanzig formalism"),
    ("H -HIGNN for suspensions", "H-HIGNN for suspensions"),
    (f"reversible{EN_DASH} irreversible coupling", f"reversible{EN_DASH}irreversible coupling"),
    ("Weighted\N{HYPHEN}Average flux", "Weighted-Average flux"),
    ("Computer \N{LEFT DOUBLE QUOTATION MARK}Experiments\N{RIGHT DOUBLE QUOTATION MARK} on Fluids", 'Computer "Experiments" on Fluids'),
    ("Newton\N{RIGHT SINGLE QUOTATION MARK}s law", "Newton's law"),
    ("Flow of <i>granular</i> media in R<sup>3</sup> &amp; <scp>CFD</scp>", "Flow of granular media in R3 & CFD"),
    ("A <mml:math><mml:mi>k</mml:mi></mml:math>-omega model", "A k-omega model"),
    ('<span class="a>b">Granular</span> flow', "Granular flow"),  # a quoted `>` does not end the tag
    (
        'A <mml:math><mml:semantics><mml:mi>k</mml:mi><mml:annotation encoding="application/x-tex">k</mml:annotation>'
        "</mml:semantics></mml:math>-omega model",
        "A k-omega model",
    ),  # the annotation repeats the formula as TeX: dropped with it
    (
        '<math><semantics><mi>k</mi><annotation-xml encoding="MathML-Content"><ci>k</ci></annotation-xml>'
        '<annotation encoding="application/x-tex">k</annotation></semantics></math>-omega',
        "k-omega",
    ),
    ("<p>CO<inf>2</inf> capture by <math><mi>k</mi></math>-means</p>", "CO2 capture by k-means"),
    ('Granular <br>flow <br/>in <mml:mspace width="1em"/>silos', "Granular flow in silos"),  # void and self-closing alone
    ("Granular flow<br/>in silos", "Granular flow in silos"),  # a line break separates the words it joins
    ("Bounds x<y and z>0", "Bounds x<y and z>0"),  # no markup: stays
    ("Bounds x<b and y>0", "Bounds x<b and y>0"),  # resembles a `b` tag, but no `</b>` follows: stays
    ("Bounds x&lt;b and y&gt;0", "Bounds x<b and y>0"),
    ("Bounds x<b and y>0 in <b>bold</b>", "Bounds x<b and y>0 in bold"),  # `</b>` pairs with the nearest `<b>`
    ("<b>Bounds x&lt;b and y&gt;0</b>", "Bounds x<b and y>0"),  # a bare word makes no tag, so the inequality stays inside bold
    ("a <i> b", "a <i> b"),  # no closing tag: stays
    ("x</i> and <i>y", "x</i> and <i>y"),  # a closing tag before its opening tag: both stay
    ("A &amp;amp; B", "A & B"),  # escaped twice
    ("Cafe\N{COMBINING ACUTE ACCENT}\N{NO-BREAK SPACE} and   tea\n", "Caf\N{LATIN SMALL LETTER E WITH ACUTE} and tea"),
    (f"Fluids {EN_DASH} a review - part 1", f"Fluids {EN_DASH} a review - part 1"),  # spaced on both sides: stays
]


@pytest.mark.parametrize(("raw", "clean"), CASES)
def test_clean_title_applies_each_rule_and_is_idempotent(raw: str, clean: str) -> None:
    assert typography.clean_title(raw) == clean
    assert typography.clean_title(clean) == clean


def test_clean_name_applies_each_name_rule_and_is_idempotent() -> None:
    # the apostrophe escaped twice, a non-breaking hyphen, a combining diaeresis and trailing spaces
    raw = "Sea\N{RIGHT SINGLE QUOTATION MARK}n O&amp;#39;Brien\N{NON-BREAKING HYPHEN}Mu\N{COMBINING DIAERESIS}ller\N{NO-BREAK SPACE} "
    clean = "Sea'n O'Brien-M\N{LATIN SMALL LETTER U WITH DIAERESIS}ller"
    assert typography.clean_name(raw) == clean
    assert typography.clean_name(clean) == clean
