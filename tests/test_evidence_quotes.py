"""Tests of quote verification: the stages, their status ceilings and the page logic.

Responsibilities:
  - Check one case per branch of verify_quote (short quote, also under a lower minimum or empty, no text layer, exact,
    line-break hyphenation with a line feed, CRLF, a Unicode hyphen, the pdfium marker or a page break, fuzzy, changed
    number, added negation, quote on another page with or without text in the stated range, similar passage on the next
    page, page range) and the normalization of ligatures, quotes, dashes, soft hyphens and no-break spaces
  - Check the reviewed false verifications: matches inside words or numbers, characters dropped by the normalized
    stage, a hyphen before a space or a minus sign before a line break undone as line-break hyphenation, notation
    collapsed by normalization, a quote on the next page, fuzzy scores of part of the quote or window, signed numbers
    and quoted negations, and a rejected fuzzy hit that hides an eligible one
  - Check pdfium's mark between a letter and a non-lowercase letter read as a hyphen, and a digit or a real hyphen not
  - Check that a compound split at its hyphen at a line end (pdfium's mark or a hyphen, with several hyphens, beside a
    split word, under each page rule, located on one page) verifies with its hyphen only when the document writes it
    whole and never with a hyphen missing, not across a hyphen and a space, and never from inside a split word
  - Check that joining the line-break hyphenation of a raw text (`join_wraps`) keeps every other line break
  - Check that `locate_quote` finds every bounded occurrence on one page alone and maps it onto the raw text (ligature,
    line-break hyphen, soft hyphen, a final combining mark)
  - Pin the known false join of a suspended hyphen before a line break and a lowercase word

Design principles:
  - Pure strings, no PDF; page texts are short synthetic sentences that differ in exactly the property under test

This module does NOT:
  - Read PDFs or the page-text cache (test_evidence_text owns that)
"""

import pytest

from literature_evidence_map.evidence import evidence_quotes as quotes

PAGES = (
    "Diffusion models map between noise and image spaces and the sampler learns the denoising map",
    "of the underlying equation on a fixed grid. The experiment was repeated with 5 seeds, and the results are stable across all of them.",
    "A different third page discusses unrelated boundary conditions in considerable detail.",
)
SENTENCE = "The experiment was repeated with 5 seeds, and the results are stable across all of them."
PROBE = "The sensor probe was held at 5 volts during every independent test."
SHARED = "and the results are stable across all of them in every configuration."
STUDY = "In this study the {} was repeated with several independent seeds."
STUDY_QUOTE = "the experiment was repeated with several independent seeds"
GUIDANCE_QUOTE = "We train with classifier-free guidance at every noise level"
WRAPPED_GUIDANCE = "We train with classifier-\nfree guidance at every noise level of the sampler."
COMPOUND_WRITTEN = "Without classifier-free guidance the samples lose fidelity."  # the compound written whole elsewhere
STATE_WRITTEN = "A state-of-the-art baseline."  # a compound with several hyphens written whole elsewhere
ON_PAGE_2 = ("verified_normalized", 2, "match with line-break hyphenation undone")


def test_status_set_is_closed() -> None:
    assert quotes.QUOTE_STATUSES == ("verified", "verified_normalized", "needs_review", "unverified", "no_text")


def test_short_quote_is_unverified() -> None:
    check = quotes.verify_quote("image spaces", PAGES, 1)
    assert (check.status, check.page, check.reason) == ("unverified", None, "quote too short")


def test_a_lower_minimum_verifies_a_short_quote_and_an_empty_one_never() -> None:
    assert quotes.verify_quote("image spaces", PAGES, 1, minimum=1).status == "verified"
    assert quotes.verify_quote(" ", PAGES, 1, minimum=0).reason == "quote too short"


def test_pages_without_letters_are_no_text() -> None:
    assert quotes.verify_quote(SENTENCE, ("", " \n", "..."), 2).status == "no_text"
    assert quotes.verify_quote(SENTENCE, ("", ""), None).status == "no_text"


def test_exact_quote_across_a_page_break() -> None:
    check = quotes.verify_quote("the sampler learns the denoising map of the underlying equation", PAGES, 1)
    assert (check.status, check.page, check.score) == ("verified", 1, 100.0)


def test_page_none_finds_the_page_where_the_quote_stands() -> None:
    check = quotes.verify_quote(SENTENCE, PAGES, None)
    assert (check.status, check.page) == ("verified", 2)


@pytest.mark.parametrize("first_page", ["", PAGES[0]], ids=["empty", "other-text"])
def test_quote_starting_on_the_next_page_is_found_there_not_on_the_stated_page(first_page: str) -> None:
    check = quotes.verify_quote(SENTENCE, (first_page, PAGES[1]), 1)
    assert (check.status, check.page, check.reason) == ("needs_review", 2, "found on page 2")


@pytest.mark.parametrize(
    ("quote", "text", "status"),
    [
        ("able during every independent test", "The readings were unstable during every independent test.", "needs_review"),
        ("The sensor probe was held at 5", PROBE.replace("5 volts", "52 volts"), "unverified"),
        ("The sensor probe was held at 5", PROBE.replace("5 volts", "5.2 volts"), "unverified"),
        ("5 volts during every independent test.", PROBE.replace("5 volts", "-5 volts"), "unverified"),
        ("5 volts during every independent test.", PROBE.replace("5 volts", "1.5 volts"), "unverified"),
    ],
    ids=["inside-a-word", "digit-follows", "decimals-follow", "sign-precedes", "integer-part-precedes"],
)
def test_match_inside_a_word_or_number_is_not_verified(quote: str, text: str, status: str) -> None:
    assert quotes.verify_quote(quote, (text,), 1).status == status


def test_every_occurrence_is_checked_for_boundaries() -> None:
    text = "The readings were unstable during every independent test, then stable during every independent test."
    check = quotes.verify_quote("stable during every independent test", (text,), 1)
    assert (check.status, check.page) == ("verified", 1)


@pytest.mark.parametrize(
    "pages",
    [
        (STUDY.format("experi-\nment"),),
        (STUDY.format("experi-\r\nment"),),
        (STUDY.format("experi\N{HYPHEN} \r\n\tment"),),
        (STUDY.format("experi\U0000fffement"),),
        (STUDY.format("experi\U0000fffe\r\nment"),),
        ("In this study the experi-", "ment was repeated with several independent seeds."),
    ],
    ids=["line-feed", "crlf", "unicode-hyphen-and-spaces", "pdfium-marker", "pdfium-marker-and-line-break", "page-break"],
)
def test_hyphenated_line_break_is_verified_normalized(pages: tuple[str, ...]) -> None:
    check = quotes.verify_quote(STUDY_QUOTE, pages, 1)
    assert (check.status, check.page) == ("verified_normalized", 1)


@pytest.mark.parametrize(
    ("raw", "written", "status"),
    [
        ("Navier\ufffeStokes", "Navier-Stokes", "verified_normalized"),
        ("Navier\ufffe \r\n\tStokes", "Navier-Stokes", "verified_normalized"),
        ("GOOP\ufffe3D", "GOOP-3D", "needs_review"),  # a digit after the mark: not a hyphen
        ("Navier-\nStokes", "Navier-Stokes", "needs_review"),  # a real hyphen joins only before a lowercase letter
    ],
    ids=["marker-between-letters", "marker-spaces-and-line-break", "marker-before-a-digit", "real-hyphen-and-line-break"],
)
def test_pdfium_marker_before_a_non_lowercase_letter_reads_as_a_hyphen(raw: str, written: str, status: str) -> None:
    page = f"The learned model uses {raw} in every rollout of the benchmark."
    check = quotes.verify_quote(f"The learned model uses {written} in every rollout of the benchmark.", (page,), 1)
    assert (check.status, check.page) == (status, 1)


@pytest.mark.parametrize(
    "raw",
    ["classifier\ufffe\nfree", "classifier\ufffe free", "classifier\ufffefree", "classifier-\r\nfree", "classifier\N{HYPHEN}\n\tfree"],
    ids=["marker-and-line-break", "marker-and-space", "marker-alone", "hyphen-and-crlf", "unicode-hyphen-line-break-and-tab"],
)
def test_compound_split_at_its_hyphen_verifies_with_the_hyphen_the_document_writes(raw: str) -> None:
    pages = (f"We train with {raw} guidance at every noise level of the sampler.", COMPOUND_WRITTEN)
    check = quotes.verify_quote(GUIDANCE_QUOTE, pages, 1)
    assert (check.status, check.page) == ("verified_normalized", 1)
    assert quotes.verify_quote(GUIDANCE_QUOTE.replace("-", ""), pages, 1).status == "verified_normalized"  # the joined reading


def test_a_compound_split_before_an_uppercase_letter_verifies_when_written_whole() -> None:
    pages = ("The learned model uses Navier-\nStokes in every rollout of the benchmark.", "The Navier-Stokes equations hold.")
    check = quotes.verify_quote("The learned model uses Navier-Stokes in every rollout of the benchmark.", pages, 1)
    assert (check.status, check.page) == ("verified_normalized", 1)


def test_a_compound_with_several_hyphens_split_at_one_verifies_when_written_whole() -> None:
    pages = ("We compare against a state-of-the-\nart sampler at every noise level.", STATE_WRITTEN)
    check = quotes.verify_quote("We compare against a state-of-the-art sampler at every noise level", pages, 1)
    assert (check.status, check.page) == ("verified_normalized", 1)


@pytest.mark.parametrize(
    ("pages", "quote"),
    [
        ((STUDY.format("experi-\nment"),), STUDY_QUOTE.replace("experiment", "experi-ment")),
        ((WRAPPED_GUIDANCE, COMPOUND_WRITTEN, "A classifierfree variant samples faster."), GUIDANCE_QUOTE),
        (("We compare against a state-of-theart sampler at every noise level.", STATE_WRITTEN), "We compare against a state-of-the-art sampler"),
        ((WRAPPED_GUIDANCE.replace("-\n", "- "), COMPOUND_WRITTEN), GUIDANCE_QUOTE),
        ((WRAPPED_GUIDANCE.replace("classifier-\nfree", "classifierf-\nree"), COMPOUND_WRITTEN), GUIDANCE_QUOTE),
        ((WRAPPED_GUIDANCE, COMPOUND_WRITTEN, "A classifierf-\nree variant samples faster."), GUIDANCE_QUOTE),
    ],
    ids=[
        "written-nowhere-else",
        "also-written-closed",
        "also-written-partly-closed",
        "hyphen-and-space-without-a-line-break",
        "split-at-another-place",
        "also-written-closed-across-a-line-break",
    ],
)
def test_a_hyphen_stands_for_a_join_only_in_a_word_written_with_it_and_never_without(pages: tuple[str, ...], quote: str) -> None:
    assert quotes.verify_quote(quote, pages, 1).status == "needs_review"


def test_a_compound_quote_never_starts_or_ends_inside_a_split_word() -> None:
    starts = ("The experi-\nment uses classifier-\nfree guidance during every rollout of the sampler.", COMPOUND_WRITTEN)
    ends = ("We use classifier-\nfree guidance in every experi-\nment of the study.", COMPOUND_WRITTEN)
    assert quotes.verify_quote("ment uses classifier-free guidance during every rollout", starts, 1).status == "needs_review"
    assert quotes.verify_quote("We use classifier-free guidance in every experi", ends, 1).status == "needs_review"


def test_a_quote_with_a_split_word_and_a_split_compound_verifies() -> None:
    pages = ("The experi-\nment used classifier-\nfree guidance at every noise level of the sampler.", COMPOUND_WRITTEN)
    check = quotes.verify_quote("The experiment used classifier-free guidance at every noise level", pages, 1)
    assert (check.status, check.page) == ("verified_normalized", 1)


@pytest.mark.parametrize(
    ("pages", "page", "expected"),
    [
        ((COMPOUND_WRITTEN, WRAPPED_GUIDANCE), None, ON_PAGE_2),
        ((COMPOUND_WRITTEN, WRAPPED_GUIDANCE), 2, ON_PAGE_2),
        ((COMPOUND_WRITTEN, WRAPPED_GUIDANCE), 1, ("needs_review", 2, "found on page 2")),
        (("A different page.", "We train with classifier\ufffe", "free guidance at every noise level.", COMPOUND_WRITTEN), None, ON_PAGE_2),
    ],
    ids=["no-page", "stated-page", "other-stated-page", "across-a-page-break"],
)
def test_a_split_compound_follows_the_page_rules(pages: tuple[str, ...], page: int | None, expected: tuple[str, int, str]) -> None:
    check = quotes.verify_quote(GUIDANCE_QUOTE, pages, page)
    assert (check.status, check.page, check.reason) == expected


def test_join_wraps_joins_a_line_break_hyphen_and_keeps_every_other_line_break() -> None:
    assert quotes.join_wraps("An experi-\nment of\nNavier-\nStokes flow") == "An experiment of\nNavier-\nStokes flow"


def test_locate_quote_maps_every_occurrence_on_one_page_onto_the_raw_text() -> None:
    page = "Fig. 2 shows it.\r\nFigure 2: The ﬁne mesh of the experi-\r\nment with soft­hyphen. Figure 2: The fine mesh of the"
    exact = quotes.locate_quote("Figure 2: The fine mesh of the", page)
    assert [(status, page[start:end]) for status, start, end in exact] == [
        ("verified", "Figure 2: The ﬁne mesh of the"),  # the ligature maps back onto its one raw character
        ("verified", "Figure 2: The fine mesh of the"),
    ]
    ((status, start, end),) = quotes.locate_quote("Figure 2: The fine mesh of the experiment", page)
    assert (status, page[start:end]) == ("verified_normalized", "Figure 2: The ﬁne mesh of the experi-\r\nment")
    caption = "Figure 3: Samples with classifier-\r\nfree guidance at scale 4."
    assert quotes.locate_quote("Figure 3: Samples with classifier-free guidance", caption) == ()  # written whole nowhere
    ((status, start, end),) = quotes.locate_quote("Figure 3: Samples with classifier-free guidance", caption, document=(caption, COMPOUND_WRITTEN))
    assert (status, caption[start:end]) == ("verified_normalized", "Figure 3: Samples with classifier-\r\nfree guidance")
    ((_, start, end),) = quotes.locate_quote("with softhyphen", page, minimum=1)
    assert page[start:end] == "with soft­hyphen"
    assert quotes.locate_quote("igure 2: The fine mesh of the", page) == ()  # never from inside a word
    assert quotes.locate_quote("Figure 2: The fine mesh of the experiment with", page.split("\r\n")[1]) == ()  # this page alone
    decomposed = "Figure 1: A decomposed café"
    ((_, start, end),) = quotes.locate_quote("Figure 1: A decomposed café", decomposed)
    assert decomposed[start:end] == decomposed  # the final combining mark belongs to the occurrence
    assert quotes.normalize(decomposed[start:end]) == quotes.normalize("Figure 1: A decomposed café")


def test_hyphenation_across_a_page_break_counts_for_the_page_where_the_match_starts() -> None:
    pages = ("In this study the experi-", "ment was re-\npeated with several independent seeds.")
    check = quotes.verify_quote("was repeated with several independent seeds", pages, None)
    assert (check.status, check.page) == ("verified_normalized", 2)


@pytest.mark.parametrize(
    ("quote", "text"),
    [
        (STUDY_QUOTE, STUDY.format("experi- ment")),
        (STUDY_QUOTE, STUDY.format("experi-\tment")),
        (STUDY_QUOTE.replace("experiment", "experi- ment"), STUDY.format("experiment")),
        ("the residual r = uv stays below the tolerance", "In every run the residual r = u\N{MINUS SIGN}\nv stays below the tolerance."),
    ],
    ids=["hyphen-and-space-in-the-page", "hyphen-and-tab-in-the-page", "hyphen-and-space-in-the-quote", "minus-before-a-line-break"],
)
def test_hyphen_without_line_break_or_minus_before_one_is_kept(quote: str, text: str) -> None:
    check = quotes.verify_quote(quote, (text,), 1)
    assert (check.status, check.page) == ("needs_review", 1)


def test_suspended_hyphen_before_a_line_break_is_a_known_false_join() -> None:
    """A suspended hyphen at a line end before a lowercase word reads as a line-break hyphen; keeping it stays exact."""
    pages = ("Die Ein-\nund Ausgabe der Messdaten wird in jedem Lauf protokolliert.",)
    kept = quotes.verify_quote("Die Ein- und Ausgabe der Messdaten wird in jedem Lauf protokolliert", pages, 1)
    joined = quotes.verify_quote("Die Einund Ausgabe der Messdaten wird in jedem Lauf protokolliert", pages, 1)
    assert (kept.status, joined.status) == ("verified", "verified_normalized")


@pytest.mark.parametrize(
    ("quote", "pages", "status", "reason"),
    [
        (
            "now here in trial results",
            ("The protocol was revised and is in use now", "herein trial results are reported for every site."),
            "needs_review",
            "similar",
        ),
        (PROBE.replace("5 volts", "1.5 volts"), (PROBE.replace("5 volts", "15 volts"),), "unverified", "numbers"),
        (PROBE, (PROBE.replace("5 volts", "-5 volts"),), "unverified", "numbers"),
    ],
    ids=["space-moved", "decimal-point-dropped", "sign-dropped"],
)
def test_normalized_stage_drops_no_character_but_line_break_hyphens(quote: str, pages: tuple[str, ...], status: str, reason: str) -> None:
    check = quotes.verify_quote(quote, pages, 1)
    assert (check.status, reason in check.reason) == (status, True)


def test_one_changed_word_is_needs_review_never_verified() -> None:
    quote = SENTENCE.replace("stable", "robust")
    check = quotes.verify_quote(quote, PAGES, 2)
    assert check.status == "needs_review"
    assert quotes.FUZZY_MIN_SCORE <= check.score < 100.0


@pytest.mark.parametrize(
    ("quote", "text"),
    [
        ("Several unrelated words come first in this long quote, followed by a passage that the page shares: " + SHARED, SHARED),
        (
            "The probe readings were consistent during each independent trial",
            "The probe readings were consistent during every independent trial" + "q" * 90 + " overall.",
        ),
    ],
    ids=["page-holds-only-the-end-of-the-quote", "window-widened-over-an-unmatched-token"],
)
def test_fuzzy_score_compares_the_whole_quote_with_the_whole_window(quote: str, text: str) -> None:
    check = quotes.verify_quote(quote, (text,), 1)
    assert (check.status, check.score < quotes.FUZZY_MIN_SCORE) == ("unverified", True)


@pytest.mark.parametrize(
    "quote",
    [SENTENCE.replace("5 seeds", "7 seeds"), SENTENCE.replace("5 seeds", "-5 seeds").replace("stable", "robust")],
    ids=["changed", "sign-added"],
)
def test_changed_number_is_unverified(quote: str) -> None:
    check = quotes.verify_quote(quote, PAGES, 2)
    assert check.status == "unverified"
    assert "numbers" in check.reason


@pytest.mark.parametrize(
    "negated",
    ["are not stable", "are 'not' stable", "aren't stable"],
    ids=["word", "quoted-word", "contraction"],
)
def test_added_negation_is_unverified(negated: str) -> None:
    check = quotes.verify_quote(SENTENCE.replace("are stable", negated), PAGES, 2)
    assert check.status == "unverified"
    assert "negations" in check.reason


def test_rejected_fuzzy_hit_does_not_hide_an_eligible_one_on_another_page() -> None:
    pages = (SENTENCE.replace("5 seeds", "7 seeds"), SENTENCE.replace("stable", "steady"), PAGES[2])
    check = quotes.verify_quote(SENTENCE, pages, None)
    assert (check.status, check.page) == ("needs_review", 2)
    assert quotes.FUZZY_MIN_SCORE <= check.score < 100.0


@pytest.mark.parametrize(
    ("quote", "status", "reason"),
    [(SENTENCE, "needs_review", "similar passage on page 2"), (SENTENCE.replace("5 seeds", "7 seeds"), "unverified", "numbers")],
    ids=["eligible", "changed-number"],
)
def test_similar_passage_starting_on_the_next_page_is_reported_there(quote: str, status: str, reason: str) -> None:
    check = quotes.verify_quote(quote, (PAGES[0], SENTENCE.replace("stable", "robust")), 1)
    assert (check.status, check.page, reason in check.reason) == (status, 2, True)
    assert quotes.FUZZY_MIN_SCORE <= check.score < 100.0


@pytest.mark.parametrize(
    ("pages", "page", "found"),
    [(PAGES, 3, 2), (("", "", SENTENCE), 1, 3)],
    ids=["stated-page-with-text", "stated-range-without-text"],
)
def test_quote_on_another_page_needs_review(pages: tuple[str, ...], page: int, found: int) -> None:
    check = quotes.verify_quote(SENTENCE, pages, page)
    assert (check.status, check.page, check.reason) == ("needs_review", found, f"found on page {found}")


def test_missing_quote_is_unverified() -> None:
    check = quotes.verify_quote("Gradient descent converges quadratically on every convex problem", PAGES, 2)
    assert (check.status, check.page, check.score < quotes.FUZZY_MIN_SCORE) == ("unverified", None, True)


@pytest.mark.parametrize("page", [0, 4])
def test_page_out_of_range_raises(page: int) -> None:
    with pytest.raises(ValueError, match="outside"):
        quotes.verify_quote(SENTENCE, PAGES, page)


def test_normalize_resolves_ligatures_quotes_dashes_soft_hyphens_and_spaces() -> None:
    raw = (
        "  e\N{LATIN SMALL LIGATURE FFI}cient \N{LEFT DOUBLE QUOTATION MARK}flow\N{RIGHT DOUBLE QUOTATION MARK}"
        "\N{RIGHT SINGLE QUOTATION MARK}s\N{EN DASH}range \N{MINUS SIGN} co\N{SOFT HYPHEN}re\n\tend\N{NO-BREAK SPACE}\N{NARROW NO-BREAK SPACE}now "
    )
    assert quotes.normalize(raw) == 'efficient "flow"\'s-range - core end now'
    assert quotes.normalize(" ".join(map(chr, range(0xFB00, 0xFB07)))) == "ff fi fl ffi ffl ft st"


def test_normalize_keeps_superscripts_subscripts_greek_letters_and_symbols() -> None:
    notation = "x\N{SUPERSCRIPT TWO} H\N{SUBSCRIPT TWO}O \N{MICRO SIGN}m \N{VULGAR FRACTION ONE HALF} \N{DEGREE CELSIUS} \N{GREEK PHI SYMBOL}"
    assert quotes.normalize(notation) == notation
    check = quotes.verify_quote("The model uses x2 in every comparison", ("The model uses x\N{SUPERSCRIPT TWO} in every comparison",), 1)
    assert check.status == "unverified"
