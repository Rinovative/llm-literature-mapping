"""Tests of the typographic cleaning of source titles and author names on real OpenAlex cases.

Responsibilities:
  - Check each title rule once: entities (nested ones too) and JATS/MathML tags (one with a quoted `>` in an attribute,
    unprefixed MathML, a self-closing tag), a MathML annotation dropped with its content, NFC and whitespace, U+2010,
    `--`, a one-sided dash space, curly quotes; and idempotence
  - Check that no literal text goes: a dash spaced on both sides, an HTML element, an inequality that is no markup or
    only resembles a tag (escaped too), and a tag without its pair stay, and a closing tag pairs with the nearest opening
    tag
  - Check the name cleaning once, with a nested entity, and its idempotence
  - Check the accent folding once per rule (a spacing accent inside a word, a space after a spacing accent or before a
    combining mark that splits a word, a precomposed letter with its case kept, a spacing accent NFD makes, compatibility
    characters kept, so a superscript stays apart from a subscript), that every other space stays a word boundary
    (around an accent standing alone, after a combining mark that ends a word, beside U+0060 on either side), and that
    folding a folded text changes nothing
  - Check the affiliation letters once: a lowercase letter before a capital counts glued (at a line start and inside a
    line) and at a line start spaced or alone on its line, in a text with CR LF line ends; a spaced letter inside a line
    (the article in "John Sanda, a University researcher", the conjunction "e"), an uppercase letter, a letter inside a
    word and one before a lowercase letter do not; and the marks run from "a" without a gap, so a lone letter after a
    gap (a footnote's "y", a "g" without "a" to "f") is none; without `spaced` only the glued form counts, never an
    article at a line start

Design principles:
  - Non-ASCII characters are written by their Unicode names, so the expected texts are unambiguous

This module does NOT:
  - Test where the cleaned values are used (test_sources_identify)
"""

import pytest

from literature_evidence_map.sources import sources_typography as typography

EN_DASH = "\N{EN DASH}"
CASES = [
    ("Mori--Zwanzig formalism", f"Mori{EN_DASH}Zwanzig formalism"),
    ("H -HIGNN for suspensions", "H-HIGNN for suspensions"),
    (f"reversible{EN_DASH} irreversible coupling", f"reversible{EN_DASH}irreversible coupling"),
    ("Weighted\N{HYPHEN}Average flux", "Weighted-Average flux"),
    ("Computer \N{LEFT DOUBLE QUOTATION MARK}Experiments\N{RIGHT DOUBLE QUOTATION MARK} on Fluids", 'Computer "Experiments" on Fluids'),
    ("Newton\N{RIGHT SINGLE QUOTATION MARK}s law", "Newton's law"),
    ("Flow of <jats:italic>latent</jats:italic> media in R<jats:sup>3</jats:sup> &amp; CFD", "Flow of latent media in R3 & CFD"),
    ("A <mml:math><mml:mi>k</mml:mi></mml:math>-omega model", "A k-omega model"),
    ('<jats:italic class="a>b">Diffusion</jats:italic> sampling', "Diffusion sampling"),  # a quoted `>` does not end the tag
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
    ("<jats:p>CO<jats:sub>2</jats:sub> capture by <math><mi>k</mi></math>-means</jats:p>", "CO2 capture by k-means"),
    ('Diffusion <mml:mspace/>sampling in <mml:mspace width="1em"/>pixels', "Diffusion sampling in pixels"),  # self-closing alone
    ('Diffusion sampling<mml:mspace width="1em"/>in pixels', "Diffusion sampling in pixels"),  # a space element separates the words it joins
    ("Flow of <i>latent</i> media", "Flow of <i>latent</i> media"),  # an HTML element is no recognised tag: stays
    ("Bounds x<y and z>0", "Bounds x<y and z>0"),  # no markup: stays
    ("Bounds x<mi and y>0", "Bounds x<mi and y>0"),  # resembles an `mi` tag, but no `</mi>` follows: stays
    ("Bounds x&lt;mi and y&gt;0", "Bounds x<mi and y>0"),
    ("Bounds x<mi and y>0 in <mi>k</mi>", "Bounds x<mi and y>0 in k"),  # `</mi>` pairs with the nearest `<mi>`
    ("<mi>Bounds x&lt;mi and y&gt;0</mi>", "Bounds x<mi and y>0"),  # a bare word makes no tag, so the inequality stays inside
    ("a <mi> b", "a <mi> b"),  # no closing tag: stays
    ("x</mi> and <mi>y", "x</mi> and <mi>y"),  # a closing tag before its opening tag: both stay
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


COMPATIBLE = "Fran\N{FULLWIDTH GRAVE ACCENT}Cois, \N{LATIN SMALL LIGATURE FI}ne"  # compatibility characters, no accent
FOLDED = [  # printed, folded
    ("Espa\N{SMALL TILDE}nol, Montre\N{ACUTE ACCENT}al, So\N{MODIFIER LETTER CIRCUMFLEX ACCENT}nia", "Espanol, Montreal, Sonia"),
    ("Hans Christian O\N{DIAERESIS} ttinger", "Hans Christian Ottinger"),  # the space after the accent splits the word
    ("ivan bili \N{COMBINING ACUTE ACCENT}c", "ivan bilic"),  # the space before the mark splits the word
    ("\N{LATIN CAPITAL LETTER O WITH DIAERESIS}ttinger, Bili\N{LATIN SMALL LETTER C WITH ACUTE}", "Ottinger, Bilic"),  # NFD, case kept
    ("Fran\N{GREEK VARIA}cois", "Francois"),  # NFD makes the spacing accent U+0060, which goes too
    (COMPATIBLE, COMPATIBLE),  # no NFKD: a fullwidth grave accent and a ligature stay
]
APART = [  # printed, its words: a space that splits no word at an accent stays a word boundary
    ("Ottinger \N{DIAERESIS} next", ["Ottinger", "next"]),  # an accent standing alone between spaces
    ("Hans Christian Ottinger \N{DIAERESIS}", ["Hans", "Christian", "Ottinger"]),
    ("Jose\N{COMBINING ACUTE ACCENT} Garci\N{COMBINING ACUTE ACCENT}a", ["Jose", "Garcia"]),  # decomposed: a mark ends the word before
    ("Cafe\N{COMBINING ACUTE ACCENT} Noir", ["Cafe", "Noir"]),
    ("Van \N{GRAVE ACCENT}Dyke", ["Van", "Dyke"]),  # U+0060, also LaTeX's opening quote, starts the word after
    ("Van\N{GRAVE ACCENT} Dyke", ["Van", "Dyke"]),  # or ends the word before
    ("Ann Song\N{RING ABOVE}\r\nExample University", ["Ann", "Song", "Example", "University"]),  # a footnote mark after a name
    ("ANN SONG\N{RING ABOVE} Example", ["ANN", "SONG", "Example"]),
]


@pytest.mark.parametrize(
    ("printed", "folded"),
    FOLDED,
    ids=["spacing-accent-in-word", "space-after-accent", "space-before-mark", "precomposed", "spacing-accent-of-nfd", "compatibility-characters"],
)
def test_fold_accents_applies_each_rule(printed: str, folded: str) -> None:
    assert typography.fold_accents(printed) == folded


def test_fold_accents_keeps_a_superscript_apart_from_a_subscript() -> None:
    assert typography.fold_accents("x\N{SUPERSCRIPT TWO}") != typography.fold_accents("x\N{SUBSCRIPT TWO}")  # NFKD makes "x2" of both


@pytest.mark.parametrize(
    ("printed", "words"),
    APART,
    ids=[
        "accent-alone",
        "accent-alone-at-the-end",
        "mark-ends-a-word",
        "mark-ends-a-word-before-a-capital",
        "grave-starts-a-word",
        "grave-ends-a-word",
        "footnote-mark-ends-a-name",
        "footnote-mark-ends-a-name-in-capitals",
    ],
)
def test_fold_accents_keeps_every_other_word_boundary(printed: str, words: list[str]) -> None:
    assert typography.fold_accents(printed).split() == words


@pytest.mark.parametrize("printed", [printed for printed, _ in [*FOLDED, *APART]])
def test_fold_accents_is_idempotent(printed: str) -> None:
    folded = typography.fold_accents(printed)
    assert typography.fold_accents(folded) == folded


def test_affiliation_letters_are_lowercase_letters_glued_to_a_capital_or_at_a_line_start() -> None:
    page = (  # the four forms of real title pages, with the CR LF line ends of a PDFium text layer
        "Nabil T. Fadaia, John Melroseb,c\r\n"
        "a Mathematical Institute, Leiden\r\n"  # spaced at a line start
        "b\r\nJacobs R&D\r\n"  # alone on its line
        "cDepartment of Mathematics; and dDipartimento di Fisica e Astronomia"  # glued at a line start and inside a line
    )
    assert typography.affiliation_letters(page) == {"a", "b", "c", "d"}  # the conjunction "e", spaced inside a line, is none
    refused = "A Mathematical Institute; Wei Cheng, and Google; e.g. The"  # uppercase, inside a word, before a lowercase letter
    assert typography.affiliation_letters(refused) == frozenset()


def test_affiliation_letters_take_no_spaced_letter_inside_a_line() -> None:
    assert typography.affiliation_letters("John Sanda, a University researcher") == frozenset()  # the article in running text


def test_affiliation_letters_without_spaced_take_the_glued_form_alone() -> None:
    page = "a University Research Group\r\nbDepartment of Physics"  # an article at a line start, then a glued mark
    assert (typography.affiliation_letters(page), typography.affiliation_letters(page, spaced=False)) == ({"a", "b"}, frozenset())
    assert typography.affiliation_letters("aDepartment\r\nbGoogle Research", spaced=False) == {"a", "b"}


def test_affiliation_letters_run_from_a_without_a_gap() -> None:
    assert typography.affiliation_letters("a Mathematical Institute\nbGoogle Research\ny Deceased 2020") == {"a", "b"}  # a footnote's "y"
    assert typography.affiliation_letters("g Graduate Institute") == frozenset()  # no marks "a" to "f"
