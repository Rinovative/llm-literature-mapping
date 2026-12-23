"""Tests of the citation labels, work keys and PDF names (REFERENCE.md section 2).

Responsibilities:
  - Check the label forms, the transliteration (Greek by ISO 843, Cyrillic by ISO 9, another script refused in a name and
    dropped from a title), compound and title rules, each shortening step, the year range, the collision suffixes and the
    unique PDF names next to existing works; a folder name (umlauts and spaces, the cut at a word boundary, the refusal of
    a text without ASCII letter or digit)
  - Check the label format by one to four families and a missing year, its read-back in any script, the key authors of
    the families and the refusal of families whose label would not read back

Design principles:
  - One representative per branch with short synthetic titles; lengths are built from repeated tokens

This module does NOT:
  - Run the keys over a real dataset
"""

from collections.abc import Mapping

import pytest

from literature_evidence_map.project import project_keys as keys

_LONG = "Alpha" * 8  # 40 characters, a significant word
_DOTLESS_I = "\N{LATIN SMALL LETTER DOTLESS I}"


def _authors(*names: str, et_al: bool = False) -> keys.CitationAuthors:
    return keys.CitationAuthors(names, et_al)


def _key(year: int | None, names: tuple[str, ...], title: str, *, et_al: bool = False) -> str:
    return keys.work_key(year, keys.CitationAuthors(names, et_al), title)


def _names(entries: list[tuple[int | None, keys.CitationAuthors, str]], existing: Mapping[str, str | None] | None = None) -> list[tuple[str, str]]:
    return [(names.key, names.pdf_name) for names in keys.assign_names(entries, existing or {})]


@pytest.mark.parametrize(
    ("label", "names", "et_al"),
    [
        ("Fadai (o. J.)", ("Fadai",), False),
        ("Ayuk, Ogunmodimu (2027)", ("Ayuk", "Ogunmodimu"), False),
        ("Lin, Su et al. (2026)", ("Lin", "Su"), True),
        ("Smith et al. (2020)", ("Smith",), True),
        ("Kim, Jun, Jung (2025)", ("Kim", "Jun"), True),  # three listed names: the first two plus et al.
    ],
)
def test_parse_citation_label_forms(label: str, names: tuple[str, ...], *, et_al: bool) -> None:
    assert keys.parse_citation_label(label) == keys.CitationAuthors(names, et_al)


@pytest.mark.parametrize("label", ["Fadai 2020", "A, , C (2020)", ", B (2020)", "A, B, (2020)", "(2020)", "", "李 (2020)"])
def test_parse_citation_label_refuses(label: str) -> None:
    with pytest.raises(ValueError, match="citation label"):
        keys.parse_citation_label(label)


def test_names_are_transliterated_and_joined() -> None:
    authors = keys.CitationAuthors(("Müller-Schmidt", "van der Waals"), et_al=False)
    assert keys.work_key(2020, authors, "Graphs") == "2020_MuellerSchmidt_vanderWaals_Graphs"
    assert _key(2020, ("Bilić",), "Graphs") == "2020_Bilic_Graphs"
    assert _key(2020, ("Søren", "Łukasz"), "Graphs") == "2020_Soren_Lukasz_Graphs"
    assert _key(2020, ("A", "B"), "Graphs", et_al=True) == "2020_A_B_etal_Graphs"
    assert _key(2020, ("A",), "Graphs", et_al=True) == "2020_A_etal_Graphs"


@pytest.mark.parametrize("name", ["张", "Petrov-张"])
def test_name_with_a_letter_outside_the_transliteration_is_refused(name: str) -> None:
    with pytest.raises(ValueError, match="author name"):
        _authors(name)


@pytest.mark.parametrize(
    ("name", "ascii_name"),
    [
        ("Σαμαρά", "Samara"),
        ("Παπαδόπουλος", "Papadopoulos"),
        ("Ευκλείδης", "Eukleidis"),  # upsilon after epsilon is u
        ("Θεοφάνης", "Theofanis"),  # a capital digraph keeps its second letter small
        ("Ουρανία", "Ourania"),
        ("Ταΰγετος", "Taygetos"),  # a dialytika keeps upsilon a y
        ("Σ\N{GREEK SMALL LETTER ALPHA WITH MACRON}\N{COMBINING ACUTE ACCENT}υρα", "Saura"),  # noqa: RUF001 - Greek on purpose; a separate mark keeps the diphthong
        ("Σα\N{GREEK SMALL LETTER UPSILON WITH MACRON}\N{COMBINING DIAERESIS}ρα", "Sayra"),  # noqa: RUF001 - Greek on purpose; a separate dialytika breaks it
        ("\N{COMBINING ACUTE ACCENT}Σαμαρά", "Samara"),  # a mark without a letter before it passes
        ("Чебышёв", "Cebysev"),
        ("Ковалевская", "Kovalevskaa"),
        ("Ђорђевић", "Dordevic"),
        ("Ильин", "Ilin"),  # the soft sign is dropped
    ],
)
def test_greek_and_cyrillic_names_are_transliterated_for_the_key(name: str, ascii_name: str) -> None:
    assert _key(2020, (name,), "Graphs") == f"2020_{ascii_name}_Graphs"


def test_a_greek_title_word_is_transliterated_and_a_cjk_one_dropped() -> None:
    assert _key(2020, ("Ab",), "Μηχανική Graphs") == "2020_Ab_Michaniki_Graphs"
    assert _key(2020, ("Ab",), "张 Graphs Networks") == "2020_Ab_Graphs_Networks"


@pytest.mark.parametrize(
    ("families", "year", "label", "et_al"),
    [
        (["Kennedy"], 2000, "Kennedy (2000)", False),
        (["Kennedy", "O'Hagan"], 2000, "Kennedy, O'Hagan (2000)", False),
        (["Kim", "Pajouheshgar", "Lee"], 2026, "Kim, Pajouheshgar et al. (2026)", True),
        (["van der Waals", "B", "C", "D"], None, "van der Waals, B et al. (n.d.)", True),
        (["Σαμαρά", "Чебышёв", "C"], 2020, "Σαμαρά, Чебышёв et al. (2020)", True),
    ],
)
def test_citation_label_formats_and_reads_back_to_the_first_two_families(families: list[str], year: int | None, label: str, *, et_al: bool) -> None:
    assert keys.citation_label(families, year) == label
    assert keys.citation_label_names(label) == (tuple(families[:2]), et_al)
    assert keys.citation_authors(families) == keys.CitationAuthors(tuple(families[:2]), et_al)


@pytest.mark.parametrize("families", [[], [""], ["A, B"], ["A (B)"], [" A"], ["A et al."]])
def test_citation_label_refuses_families_that_do_not_read_back(families: list[str]) -> None:
    with pytest.raises(ValueError, match=r"citation label|reads back"):
        keys.citation_label(families, 2020)


def test_title_part_drops_articles_and_keeps_small_words_up_to_second_significant_word() -> None:
    assert _key(2020, ("Sanchez",), "Learning to Simulate Complex Physics") == "2020_Sanchez_Learning_to_Simulate"
    assert _key(2020, ("Ab",), "The Über-Größe der Netze: eine Studie") == "2020_Ab_Ueber_Groesse_Netze"


def test_title_words_are_transliterated_and_other_letters_dropped() -> None:
    assert _key(2020, ("Ab",), f"K{_DOTLESS_I}r{_DOTLESS_I}kkale Æsir Studies") == "2020_Ab_Kirikkale_Aesir"
    assert _key(2020, ("Ab",), "\N{GREEK SMALL LETTER ALPHA}-Helix Packing") == "2020_Ab_a_Helix_Packing"  # Greek by ISO 843
    assert _key(2020, ("Ab",), "\N{HIRAGANA LETTER A}-Helix Packing") == "2020_Ab_Helix_Packing"


def test_compounds_are_one_word_and_separators_split_words() -> None:
    assert _key(2020, ("Ab",), "Physics-informed Neural Networks for PDEs") == "2020_Ab_Physics_informed_Neural"
    assert _key(2020, ("Ab",), "Navier\N{EN DASH}Stokes Solvers") == "2020_Ab_Navier_Stokes_Solvers"
    assert _key(2020, ("Ab",), "Navier\N{FULLWIDTH HYPHEN-MINUS}Stokes Solvers") == "2020_Ab_Navier_Stokes_Solvers"
    assert _key(2020, ("Ab",), "State-of-the-art Methods") == "2020_Ab_State_of_the_art_Methods"  # a compound keeps all parts
    assert _key(2020, ("Ab",), "A-stable Integrators for Stiff Systems") == "2020_Ab_A_stable_Integrators"
    assert _key(2020, ("Ab",), "Graphs in-between Trees") == "2020_Ab_Graphs_in_between_Trees"  # all parts small: a small word
    assert _key(2020, ("Ab",), "Solid/Fluid Coupling") == "2020_Ab_Solid_Fluid"
    assert _key(2020, ("Ab",), "Navier \N{EN DASH} Stokes Solvers") == "2020_Ab_Navier_Stokes"  # a joiner next to a space separates
    assert _key(2020, ("Ab",), "Navier\N{EM DASH}Stokes Solvers") == "2020_Ab_Navier_Stokes"


def test_title_part_never_ends_on_a_small_word() -> None:
    assert _key(2020, ("Ab",), "A Study of Graphs") == "2020_Ab_Study_of_Graphs"
    assert _key(2020, ("Ab",), "Graphs of") == "2020_Ab_Graphs"
    assert _key(2020, ("Ab",), "Graphs") == "2020_Ab_Graphs"
    assert _key(2020, ("Ab",), "Of the In") == "2020_Ab_Of_In"  # no significant word: all words stay
    assert _key(2020, ("Ab",), "The") == "2020_Ab"


def test_a_folder_name_transliterates_joins_words_and_cuts_at_a_word_boundary() -> None:
    assert keys.folder_name("Lösungen für Navier-Stokes (2D)") == "Loesungen_fuer_Navier_Stokes_2D"
    assert keys.folder_name("Résumé Ergebnis Vergleichsliteratur", limit=15) == "Resume_Ergebnis"  # the next word would pass 15
    assert keys.folder_name("Vergleichsliteratur", limit=8) == "Vergleic"  # a first word longer than the limit is cut
    assert keys.folder_name("Partikelbewegung, Kontakte und Randgeometrie", limit=40) == "Partikelbewegung_Kontakte"  # no cut on "und"
    long = "Granulare Prozesse und mechanisch-thermische Kopplung"  # 53 characters
    assert keys.folder_name(long) == "Granulare_Prozesse_und_mechanisch_thermische_Kopplung"  # fits the default 60
    assert keys.folder_name(long, limit=40) == "Granulare_Prozesse"  # the compound goes whole, then the "und" before it
    assert keys.folder_name("Contact Models and/or Boundary Conditions", limit=22) == "Contact_Models"  # an all-small compound
    assert keys.folder_name("mechanisch-thermische Kopplung", limit=11) == "mechanisch"  # a cut first compound, no "_" at the end
    exact, over = f"{'a' * 30} {'b' * 29}", f"{'a' * 30} {'b' * 30}"  # 60 and 61 characters as folder names
    assert (keys.folder_name(exact), keys.folder_name(over)) == (f"{'a' * 30}_{'b' * 29}", "a" * 30)  # the default limit is 60
    assert keys.folder_name("Daten und Software") == "Daten_und_Software"  # an uncut name keeps its small words
    with pytest.raises(ValueError, match="no ASCII letter or digit"):
        keys.folder_name("— 量子 —")


def test_missing_year_gives_nd() -> None:
    assert _key(None, ("Fadai",), "Graphs") == "nd_Fadai_Graphs"


@pytest.mark.parametrize("year", [999, 10_000, 10**75, True, 2020.0, "2020"])
def test_year_other_than_four_digits_is_refused(year: object) -> None:
    authors = _authors("Fadai")
    with pytest.raises(ValueError, match="year"):
        keys.work_key(year, authors, "Graphs")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="year"):
        keys.assign_names([(2020, authors, "Graphs"), (year, authors, "Graphs")], {})  # type: ignore[list-item]


def test_shortening_drops_title_words_without_leaving_a_small_word() -> None:
    first, second = _LONG, "Beta" * 7
    key = _key(2020, ("Ab",), f"{first} of {second}")
    assert key == f"2020_Ab_{first}"
    assert _key(2020, ("Ab",), f"{first} {second}") == f"2020_Ab_{first}"
    assert _key(2020, ("Ab",), f"{first} {'Beta' * 4}-{'Gamma' * 4}") == f"2020_Ab_{first}"  # a compound goes as one word


def test_shortening_replaces_the_second_author_by_etal() -> None:
    names = ("Muellerlongname", "Schmidtlongname")
    assert _key(2020, names, f"{_LONG} Beta") == f"2020_Muellerlongname_etal_{_LONG}"
    assert _key(2020, names, f"{_LONG} Beta", et_al=True) == f"2020_Muellerlongname_etal_{_LONG}"


def test_last_resort_cuts_at_the_maximum_length() -> None:
    key = _key(2020, (_LONG,), f"{_LONG} Beta")
    assert key == f"2020_{_LONG}_{_LONG}"[: keys.MAX_KEY]
    assert len(key) == keys.MAX_KEY
    # a cut that ends on the separator loses it
    assert _key(2020, ("N" * 70,), _LONG) == f"2020_{'N' * 70}"


def test_assign_names_suffixes_collisions_in_order_and_keeps_existing_keys() -> None:
    authors = _authors("Fadai")
    entries = [(2020, authors, "Graph Networks"), (2020, authors, "Graph Networks"), (None, authors, "Graph Networks")]
    assert [key for key, _ in _names(entries)] == ["2020_Fadai_Graph_Networks", "2020a_Fadai_Graph_Networks", "nd_Fadai_Graph_Networks"]
    existing = {"2020_Fadai_Graph_Networks": "2020_Fadai_Graph_Networks.pdf", "2020a_Fadai_Graph_Networks": None}
    assert [key for key, _ in _names(entries[:1] * 2 + entries[2:] * 2, existing)] == [
        "2020b_Fadai_Graph_Networks",
        "2020c_Fadai_Graph_Networks",
        "nd_Fadai_Graph_Networks",
        "nda_Fadai_Graph_Networks",
    ]


def test_keys_and_pdf_names_collide_case_insensitively() -> None:
    existing = {"2020_VanderWaals_Graph": "2020_VanderWaals_Graph_Networks.pdf"}
    assert _names([(2020, _authors("vanderWaals"), "Graph")], existing) == [("2020a_vanderWaals_Graph", "2020a_vanderWaals_Graph.pdf")]
    held = {"2020_Ab_Graph": "2020_AB_GRAPH_NETWORKS_FLUIDS.pdf"}
    assert _names([(2020, _authors("Ab"), "Graph Networks Fluids")], held) == [
        ("2020_Ab_Graph_Networks", "2020_Ab_Graph_Networks.pdf"),
    ]


def test_assign_names_continues_with_aa_after_z() -> None:
    existing = dict.fromkeys(["2020_Fadai_Graph", *(f"2020{letter}_Fadai_Graph" for letter in "abcdefghijklmnopqrstuvwxyz")])
    assert _names([(2020, _authors("Fadai"), "Graph")], existing) == [("2020aa_Fadai_Graph", "2020aa_Fadai_Graph.pdf")]


def test_assign_names_shortens_a_suffixed_key_again() -> None:
    title = f"{_LONG} {'Beta' * 6}Xyz"  # unsuffixed key has exactly 76 characters
    (first, _), (second, _) = _names([(2020, _authors("Ab"), title)] * 2)
    assert len(first) == keys.MAX_KEY
    assert second == f"2020a_Ab_{_LONG}"


def test_pdf_name_appends_further_title_words_up_to_the_limit() -> None:
    authors = _authors("Ab")
    fits = "Learning to Simulate Complex Physics with " + "G" * 66  # the PDF name has exactly 120 characters
    [(key, name)] = _names([(2020, authors, fits)])
    assert key == "2020_Ab_Learning_to_Simulate"
    assert name == f"{key}_Complex_Physics_with_{'G' * 66}.pdf"
    assert len(name) == keys.MAX_PDF_NAME == 120  # a documented limit: the longest path Windows takes
    too_long = "Learning to Simulate Complex Physics with " + "G" * 68
    assert _names([(2020, authors, too_long)]) == [(key, f"{key}_Complex_Physics.pdf")]  # "with" would end the name


def test_pdf_name_is_the_bare_key_when_nothing_more_fits() -> None:
    authors = _authors("Ab")
    assert _names([(2020, authors, "Graphs")]) == [("2020_Ab_Graphs", "2020_Ab_Graphs.pdf")]
    assert _names([(2020, authors, "Graphs of")]) == [("2020_Ab_Graphs", "2020_Ab_Graphs.pdf")]  # never ends on a small word
    [(cut, name)] = _names([(2020, _authors(_LONG), f"{_LONG} {'Beta' * 11} Gamma")])
    assert len(cut) == keys.MAX_KEY  # last-resort cut
    assert name == f"{cut}.pdf"


def test_pdf_name_continues_after_the_title_words_the_key_kept() -> None:
    # The surname equals a title word: the key keeps two title words, so the name continues with the third.
    assert _names([(2020, _authors("Graph"), "Graph Graph Graph Networks")] * 2) == [
        ("2020_Graph_Graph_Graph", "2020_Graph_Graph_Graph_Graph_Networks.pdf"),
        ("2020a_Graph_Graph_Graph", "2020a_Graph_Graph_Graph_Graph_Networks.pdf"),
    ]
    # Shortened key: the title word dropped from the key comes back in the name.
    assert _names([(2020, _authors("Muellerlongname", "Schmidtlongname"), f"{_LONG} Beta")]) == [
        (f"2020_Muellerlongname_etal_{_LONG}", f"2020_Muellerlongname_etal_{_LONG}_Beta.pdf"),
    ]


def test_pdf_names_are_unique_within_one_assignment() -> None:
    smith, smith_jones = _authors("Smith"), _authors("Smith", "Jones")
    # The first continuation would be the second work's bare name, which stays reserved for it.
    assert _names([(2020, smith, "Jones Graph Networks"), (2020, smith_jones, "Graph Networks")]) == [
        ("2020_Smith_Jones_Graph", "2020_Smith_Jones_Graph.pdf"),
        ("2020_Smith_Jones_Graph_Networks", "2020_Smith_Jones_Graph_Networks.pdf"),
    ]
    # A name an earlier work holds: the next shorter free continuation, here the bare name.
    assert _names([(2020, smith, "Jones Graph Networks Fluids"), (2020, smith_jones, "Graph Networks Fluids")]) == [
        ("2020_Smith_Jones_Graph", "2020_Smith_Jones_Graph_Networks_Fluids.pdf"),
        ("2020_Smith_Jones_Graph_Networks", "2020_Smith_Jones_Graph_Networks.pdf"),
    ]


def test_pdf_names_respect_the_existing_works() -> None:
    smith, smith_jones = _authors("Smith"), _authors("Smith", "Jones")
    held = {"2020_Smith_Jones_Graph": "2020_Smith_Jones_Graph_Networks_Fluids.pdf"}
    assert _names([(2020, smith_jones, "Graph Networks Fluids")], held) == [
        ("2020_Smith_Jones_Graph_Networks", "2020_Smith_Jones_Graph_Networks.pdf"),
    ]
    reserved: dict[str, str | None] = {"2020_Smith_Jones_Graph_Networks": None}  # an existing work without PDF keeps its bare name
    assert _names([(2020, smith, "Jones Graph Networks")], reserved) == [("2020_Smith_Jones_Graph", "2020_Smith_Jones_Graph.pdf")]
    # A key whose bare name an existing work holds collides like a key and takes the next suffix.
    bare_held = {"2020_Smith_Jones_Graph": "2020_Smith_Jones_Graph_Networks.pdf"}
    assert _names([(2020, smith_jones, "Graph Networks")], bare_held) == [
        ("2020a_Smith_Jones_Graph_Networks", "2020a_Smith_Jones_Graph_Networks.pdf"),
    ]
