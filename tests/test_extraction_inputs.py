"""Tests of the page file the agent steps read: how a page text is shown so that a copied quote loads in YAML and verifies.

Responsibilities:
  - Check per kind of U+FFFE and unloadable character that the page file shows it so that a copied quote loads in YAML
    and gets the quote check's status: `verified_normalized` across a joined word or a shown hyphen, `needs_review`
    across a U+FFFD where the fuzzy stage accepts the passage, else `unverified`
  - Check for a U+FFFE that ends a page that the next page's first character decides alike, that the next page is
    rendered as alone and that a quote copied across the page break gets the same status
  - Check that a quote found on another page than stated gets `needs_review` and a locator on the page where it was
    found, and that a quote not found gets no locator (`quote_locator`)

Design principles:
  - The page texts are short strings built in the test, so no PDF, fixture file or real content is involved

This module does NOT:
  - Test the quote matching stages (test_evidence_quotes) or the folder and PDF rules of `extraction_inputs`
"""

import re

import pytest
import yaml

from literature_evidence_map import evidence
from literature_evidence_map.extraction import extraction_inputs as inputs
from literature_evidence_map.project import project_schema as schema


@pytest.mark.parametrize(
    ("raw", "shown", "status"),
    [
        ("ope￾rator", "operator", "verified_normalized"),  # pdfium's shape: no break after the mark
        ("ope￾\r\nrator", "operator", "verified_normalized"),
        ("café￾haus", "caféhaus", "verified_normalized"),  # composed before the letter test
        ("Navier￾Stokes", "Navier-Stokes", "verified_normalized"),
        ("Navier￾ \r\n\tStokes", "Navier-Stokes", "verified_normalized"),  # the spaces and the break go
        ("￾".join("ABCDEFGHIJKL"), "-".join("ABCDEFGHIJKL"), "verified_normalized"),
        ("GOOP￾3D", "GOOP�3D", "needs_review"),
        ("t0 + ￾t", "t0 + �t", "needs_review"),  # an unmapped formula glyph
        ("x\x11y", "x�y", "needs_review"),
        ("½￾example", "½�example", "needs_review"),  # a number sign, not a letter
    ],
)
def test_a_quote_copied_from_the_page_file_loads_and_gets_the_check_status(raw: str, shown: str, status: str) -> None:
    page = f"The learned model uses {raw} in every rollout of the benchmark."
    rendered = inputs.render_pages([page]).removeprefix("=== page 1 ===\n").removesuffix("\n")
    assert rendered == f"The learned model uses {shown} in every rollout of the benchmark."
    quote = " ".join(rendered.split())  # the whole passage, copied as an agent writes it
    assert yaml.safe_load(f'quote: "{quote}"') == {"quote": quote}
    assert evidence.quotes.verify_quote(quote, [page], 1).status == status


@pytest.mark.parametrize(
    ("ending", "following", "shown"),
    [
        ("Navier￾", "stokes follows", "Navier"),  # lowercase on the next page: a syllable break, the mark goes
        ("Navier￾ \r\n\t", "\n Stokes follows", "Navier-"),  # an uppercase letter: a hyphen, the trailing whitespace goes
        ("GOOP￾", "3D follows", "GOOP�"),  # a digit: the mark stays, shown as U+FFFD
        ("GOOP￾", " \n", "GOOP�"),  # an empty next page
        ("GOOP￾", "", "GOOP�"),  # the last page
    ],
)
def test_a_page_final_mark_is_shown_by_the_first_character_of_the_next_page(ending: str, following: str, shown: str) -> None:
    pages = [f"The {ending}", following] if following else [f"The {ending}"]
    assert inputs.render_pages(pages).startswith(f"=== page 1 ===\nThe {shown}\n")


def test_the_page_after_a_page_final_mark_is_rendered_as_alone() -> None:
    following = "stokes￾3D and Navier￾Stokes follow"
    alone = inputs.render_pages([following]).removeprefix("=== page 1 ===\n")
    assert inputs.render_pages(["Navier￾", following]).endswith(f"=== page 2 ===\n{alone}")


def test_a_page_final_mark_read_across_the_page_break_verifies_with_the_quote_check() -> None:
    pages = ["The solver of Navier￾", "Stokes equations follows here.", "In other￾", "words the model is stable."]
    rendered = inputs.render_pages(pages)
    assert "of Navier-\n=== page 2 ===\nStokes equations" in rendered
    assert "In other\n=== page 4 ===\nwords" in rendered
    assert evidence.quotes.verify_quote("of Navier-Stokes equations", pages, 1).status == "verified_normalized"
    assert evidence.quotes.verify_quote("In otherwords the model is stable", pages, 3).status == "verified_normalized"


@pytest.mark.parametrize(
    ("pages", "quote", "status"),
    [
        (  # whitespace that str.strip removes at both page edges, not only spaces, tabs and line breaks
            [
                "The solver of Navier\U0000fffe\N{NO-BREAK SPACE}\N{LINE SEPARATOR}",
                "\N{PARAGRAPH SEPARATOR}\N{IDEOGRAPHIC SPACE}Stokes equations follow here.",
            ],
            "The solver of Navier-Stokes equations follow here.",
            "verified_normalized",
        ),
        (  # a lowercase character that is no word character: the quote check's pattern keeps the mark
            ["The solver of Navier\U0000fffe", "\N{CIRCLED LATIN SMALL LETTER A} marks the first case here."],
            "The solver of Navier\N{REPLACEMENT CHARACTER}\N{CIRCLED LATIN SMALL LETTER A} marks the first case here.",
            "needs_review",
        ),
    ],
)
def test_a_quote_copied_across_a_page_final_mark_gets_the_check_status(pages: list[str], quote: str, status: str) -> None:
    first, second = re.split(r"=== page \d ===\n", inputs.render_pages(pages))[1:]
    assert " ".join(f"{first.rstrip()}{second.lstrip()}".split()) == quote  # copied across the page break, its edges dropped
    assert evidence.quotes.verify_quote(quote, pages, 1).status == status


def test_a_quote_found_on_another_page_than_stated_is_located_where_it_was_found() -> None:
    pages = ["The model preserves the colour balance of every image exactly.", "Energy drifts slowly over long rollouts in every test case."]
    check, locator = inputs.quote_locator("Energy drifts slowly over long rollouts", 1, "Results", pages, "w.pdf")
    assert (check.status, check.page) == ("needs_review", 2)
    source = schema.SourceRef(artifact="pdf", ref="w.pdf")
    assert locator == schema.Locator(page=2, place="Results", quote="Energy drifts slowly over long rollouts", status="needs_review", source=source)
    assert inputs.quote_locator("Nothing like this stands anywhere", 1, "Results", pages, "w.pdf")[1] is None  # not found: no locator
