"""Tests of the review gate and the materialization of candidates.

Responsibilities:
  - Check one accepted candidate per item kind (statement kept and added, empty statement kept with a search, cell,
    implementation with its transfer premise or with a free-text question and family, relation with its kept cited
    quote located again on the target's PDF, evidence, described_by, resource-work link, setup, work and resource
    proposals, completeness keep and addition, identity proposal), the value it gates and the binding of the cited PDF
  - Check the refusals: unknown item, page texts of another PDF or none for the cited work, an action the kind does not
    take, unknown vocabulary id, a target that is no project work, a wrong or empty endpoint, the removal of an
    implementation a relation names, a quote that is not accepted, a surplus quote, a missing primary quote, a `cited`
    quote without target PDF, an identity proposal with quotes outside its value, and a selected reading that differs
    from the effective value as JSON
  - Check one accepted identity proposal per branch (a selection by its title, by a later page's short title beside an
    arXiv id on page 1 that the row's PDF location names, by a quoted DOI and by an arXiv id among the row's locations
    under a changed title; a DOI and an arXiv lookup; a PDF-only identity with an unknown year, also on a title page
    after a blank cover, and one whose year quote is a date of the review history or a dataset's year in the abstract,
    kept without year, while a year of the title block or of a copyright line below the abstract stays) with the
    evidence it keeps, its ref included, and the refusals: a reference-list DOI, a quote on a page after the document's
    reference heading, the same title under another byline, an offered but unrelated row, a printed id of another row,
    an arXiv path on another host, a later page's alias or identifier without title on page 1, an unlabelled DOI on page
    1 in place of the title, a stamp whose label stands before a longer DOI than the whole one of its quote, a selector
    nobody offered, an id not printed, of another kind, holding an e-mail address or cut from a longer DOI of the page
    that prints it whole elsewhere, a year not printed, a PDF-only byline short of a name or with a given name it does
    not print, a title quoted from the abstract (a PDF-only one, and a selection's of a cited paper beside a shared
    surname), a linked selection whose byline stands only below the abstract, a title page without abstract or section
    heading, a byline above the title, a PDF-only title or year off the title page, a title lookup other than its quote
    or with an e-mail address (also with a fullwidth at sign), a selection without title or id, a field of another
    branch even null and a PDF-only identity without its year
  - Check the earlier ends of an identity's title block on real front matter, each beside its near miss: a
    letter-spaced heading above the byline ending the block before a later abstract (a letter-spaced other word above
    it ending none), and a heading-like line (letter-spaced with a colon, after a line number, a sentence opening with
    `Highlights`) above an abstract's title, byline and year; that such a line alone makes no block (a sentence opening
    with `Highlights`, a `Highlights` line below a `Background` section with a year); that a PDF-only byline printed
    again below a `Highlights` line and split there by a blank line is still refused; and that a glued letter only an
    affiliation line of the block prints is refused for a selection (its marks from its quote) and gated for a PDF-only
    identity (its marks from its page)
  - Check that a PDF-only identity keeps no unmarked year printed between its abstract heading and a letter-spaced
    heading, a whole `Highlights`, `Graphical abstract` or `Article info` line or a heading-like line after a line
    number above it, and that a first page without an abstract or section heading has no title block: a thesis cover
    page, an ACM run of upper-case author entries, a heading after a line-number gutter
  - Check the metadata pass: a published bundle gated with its four fields and typed bibliography, a title page on
    physical page 2, the identified casing kept for a name or title equal but for case, each named refusal (a quote
    found only across pages or only fuzzily, wrong author order, a missing author, a year standing only elsewhere on the
    page, a title not in its quote, missing or surplus evidence, a reject with surplus evidence, capitals, markers in
    families, a title or a name part blank once cleaned, quotes on two pages, on page 3 or below page 1, an unreadable
    label, a reject, a work without metadata item or with page texts of another PDF, a name the schema refuses once
    cleaned), another version keeping title and year (also a null year) with the printed people, and keeping
    identified names that differ from the byline only in spelling or in initials, also compound ones (both directions),
    or with the same family and first letter (a middle initial absent or added, initials for a word, a first name
    spelled otherwise, also with an apostrophe, or joined, `family, given` also with an initial added or a first name
    spelled otherwise before the next person), while another first letter, an added given word, another family, a
    spelling with an initial, another script, a given part of an accent alone, another order, a left-out person
    absorbed or initials added beside whitespace alone between persons refuse them, the printed names gated instead
  - Check the attestation on the page's text at a quote: authors apart only at a separator (a plain space splits none,
    a given part merges none, whitespace after a marker, also after a spaced run of them, and a line break separate
    them), a compound family and a title
    wrapped at a line-end hyphen, a title that ends inside a printed number, and a year only as a whole unsigned number,
    also at a quote's edge, where the page's characters around the quote bound a year or title
  - Check the title pages of real PDFs: a short byline quote that is all the names (and one that is not, also with the
    names cut alike), a short title quote still too short, a byline quote that is the whole author run right below the
    title (on its line too; not a footnote, not after a word, not with a separator before it, at its end or opening the
    next line; a title quote reaching into it exempts nothing before it, one reaching past it anchors at the title
    itself; no name line after it, also below its affiliation lines (`Seismological Laboratory` above a left-out
    `Kamyar Azizzadenesheli`, while an affiliation line opening with a separator right after it still refuses, and an
    Elsevier heading ends the skip), or
    between the title and it, while a heading, an affiliation line with a sign, lowercase text and an affiliation
    hyphenated or led by marks are none), lowercase
    letter markers after a space, or glued before a line end, a comma or a marker symbol when the page prints them as
    affiliation marks (a glued one not before a space, not two letters, not uppercase, not a letter without that
    evidence or without its run from `a`, so `Wei Cheng,` attests no `Chen`, not an accented letter, not before a
    marker symbol or the middle dot added for real bylines, the asterisk forms U+2217, U+204E and `✱` excepted),
    affiliation lines between names (not first, not across a changed order, not without an affiliation sign, not a
    heading, no wrap across one), every occurrence of a quote, also one overlapping another, names compared case aside
    but a dotless i never as an i, LaTeX spacing accents that fold onto their own letter, a title that differs from the page in accents and in
    whitespace only beside punctuation or at a line break (not in a letter, not `Now here` for `Nowhere`, not a
    superscript for a subscript, not empty once folded), a long byline refused fast and long tokens of an affiliation
    line searched for e-mail addresses fast, as is a long run of brackets for ORCID-like spans
  - Check the print forms of real title pages, each with its guard: the marker symbols U+2217 and the arrow, and a
    marker run apart from the name as ICML prints it (neither before a left-out person), a spaced letter mark without
    evidence (a glued one still refuses) before a separator or the end (not a particle before a name word, `João Costa
    e Silva`), the middle dot between persons (not between two letters, `Marcel·lí`, which stands in a name),
    whitespace alone between persons whose display names are the record's author list (not around a left-out person,
    also not one taken into the next person's given names, not for a record of other persons, its names split
    otherwise or a given name printed otherwise, `John P. Zaniewski` for `John P Zaniewski`), an e-mail (also one starting
    like a letter or digit mark) and IEEE grades after a name (a left-out person's line with an e-mail still refuses;
    outside the quote at its line's end or opening the next line like a marker, and a grade or separator alone on a
    line skipped, but not before a person on that line or the next), a leading `By` (not another word, not in another
    version), a place line of single words ending in a country (not a left-out `Jordan Lee`, not a left-out person
    before the place) and a whole UK postcode (`OX26ED`, `SW7 2AZ`; not a marker digit glued to or apart from a left-out
    person's name, also one printed in capitals)
  - Check the closed forms of a spaced vertical bar, also after a marker, academic degrees and bracketed ORCIDs (not a
    bar without spaces, at the byline's end or in a name, a degree off the list or on a line of its own, an ORCID with a
    wrong check character, in other digits, also after the quote, or there with unmatched or doubled brackets or a digit
    too many, or with a doubled bracket on a line inside the quote, where a matched one drops as an affiliation line),
    the byline forms of the third title-page run, each with its guard: a person wrapped once in `given family` order
    (before the family or between given words, also in capitals and with an affiliation line dropped before it, the
    lines of each wrapped person kept, counted from the wrap before; not in `family, given`, not with a marker at the
    wrap, not wrapped twice, also not beside a hyphen at a line end, not after two printed words, also of one hyphenated
    given word, not with an identified author's name alone on either line), a comma glued to a marker run (not to one
    glued to a letter, nor taking part of the next person's leading mark), page-printed letter marks right after a
    marker symbol and a glued one before an asterisk form (not a letter the page prints no mark), an IEEE grade after
    whitespace on the name's line (not on the next line, not across a line break, not off the list, while one in
    parentheses on the next line still attests, and a grade alone on the line below the quote is a name line's words)
    and the ASCE grades (not `M.ASME`, not `P.E.`), and an identified name in all capitals giving no casing (the
    candidate's own capitals still refused) but counting as the identified list (another version keeping it, whitespace
    alone between persons), a byline and title in a Taylor & Francis citation box that count for
    nothing (no byline only there), nor does a title span starting or ending on a box's line in a title quote starting
    above it (title and byline refused, on the page's text and the layout view alike, while the title printed above the
    box attests), a byline quote reaching into a box from above refused (the byline alone, on both paths, across a
    one-line box, for another version and beside an occurrence that attests), and the layout view on built pages with
    annotation lines between names dropped (smaller or lighter, the locator keeping the quote, the text alone refusing)
    and gutters separating persons (also two columns on one baseline in order), never another order, a gutter inside a
    name, gaps without a clear gutter, a left-out person in the name font (also below a marker set larger than the
    names, on a smaller line, in a larger lighter one, apart by a spaced bar), a line break between two persons joined
    (nor one in a person printed `family, given`), a row moved left on an earlier row's baseline, a title line, a
    reference heading or a citation box's line dropped (nor a reference heading's refusal lost), a repeated byline
    below dropped, a wrap joined that the text does not join, or a line with
    a malformed ORCID dropped (a wrong check character, a doubled bracket below the quote); and a `B` in the envelope
    font MarVoSym read as the envelope marker glued to a name, after a marker run and as `(B)`, the names stored
    without it, never in the name font, in another symbol font, as a lower-case `b` or without layout, an envelope
    opening the byline setting no name font, also glued to the first person's initial (a left-out person below it still
    refuses), and a line of whitespace alone inside the quote taking no edit
  - Check the anchor of the title block: a reference after `References` below the real title block, a published title
    other than the work's identified one right above a byline at the page's top (while a subtitle added or other
    typography passes), a self-citation after a `References` or numbered `BIBLIOGRAPHY` heading and a published title
    block on a page after one that prints the title are refused, while an `Abstract` and `Keywords` printed before the
    title block, the title printed again after `1. Introduction` or a cover printing it only in a citation box or in
    parts on either side of one are not
  - Check that `materialize` moves the covered alternatives into one `alternative_resolved` entry beside `corrected`,
    audits the evidence a keep replaces and a corrected cell's locator and supporting quotes, writes nothing for an
    unchanged keep, writes a reviewed empty cell as null, drops the checks of a removed path with a `removed` entry and
    clears a `cited` locator on a retarget or without a page (`corrected`)
  - Check the screening gate's closed list: include, exclude and an insufficient_evidence without reason gated with no
    binding; each refusal (another action, each envelope field: search, PDF quotes, cited, premise, readings, proposal
    and reason, another outcome, a decisive outcome without reason, a criterion out of range, negative, a bool or a
    string, cited twice, a blank text or quote, a quote in another case or spacing than the abstract, an unknown reason
    field)

Design principles:
  - The in-memory project and page texts of test_review_manifest; quotes are copied from those page texts; a variant of
    ALPHA's record is built from its JSON data where a case needs another record

This module does NOT:
  - Test the quote matching stages (test_evidence_quotes) or the manifest's item list (test_review_manifest)
"""

import dataclasses
import re
import time
from collections.abc import Callable, Mapping, Sequence
from types import MappingProxyType
from typing import Any

import pytest
from test_review_manifest import ALPHA, BETA, BINDING, EPSILON, GAMMA, GRAPH, KAPPA, MU, PAGES, PROJECT, SHA, UNVERIFIED, texts

from llm_literature_mapping.evidence import evidence_layout as layout
from llm_literature_mapping.evidence import evidence_text as text
from llm_literature_mapping.project import project_checks as checks
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store
from llm_literature_mapping.review import review_gate as gate
from llm_literature_mapping.review import review_manifest as manifest
from llm_literature_mapping.review import review_model as model

MASS = {"page": 1, "place": "Abstract", "quote": "The model conserves the total mass of all particles exactly."}
UPDATE = {"page": 2, "place": "Section 2", "quote": "Momentum is conserved by the pairwise update in each step."}
PREMISE = {"page": 2, "place": "Section 2", "quote": "We build on the contact model of Beta for every collision."}
LEARNS = {"page": 3, "place": "Section 4", "quote": "The graph network learns the particle interactions from simulation data."}
DRUM = {"page": 3, "place": "Section 5", "quote": "Tests on a rotating drum confirm the rollout."}
CONTACT = {"page": 1, "place": "Abstract", "quote": "The contact model resolves every collision between two particles."}
TITLE = {"page": 1, "place": "Title", "quote": "Some unidentified paper title with several words"}
IDENTITY = {"branch": "lookup", "lookup": "title", "title": TITLE["quote"], "title_quote": TITLE}  # EPSILON's title, looked up
IMPLEMENTATION = {"name": "Mass update", "question": "How to keep mass?", "task": "Keep mass", "how": "Updates pairwise", "physics": ["G"]}
FREE_TEXT = {"question": "Which update keeps the mass?", "family": "Numerische Verfahren"}  # no guiding question, a group name

TITLE_PAGE = {"page": 1, "place": "Title page"}
BYLINE = "Karl Kappa1, Lena Lambda2 and Mia Mu*"  # as KAPPA's title page prints it
QUOTES = ("title_quote", "byline_quote", "year_quote")
PUBLISHED: dict[str, Any] = {  # KAPPA's published title page, every field corrected
    "version": "published",
    "names": [{"family": "Kappa", "given": "Karl"}, {"family": "Lambda", "given": "Lena"}, {"family": "Mu", "given": "Mia"}],
    "title": "Lattice Models of Granular Flow: A Review",
    "year": 2004,
    "title_quote": TITLE_PAGE | {"quote": "LATTICE MODELS OF GRANULAR FLOW: A REVIEW"},
    "byline_quote": TITLE_PAGE | {"quote": BYLINE},
    "year_quote": TITLE_PAGE | {"quote": "Published online 12 March 2004"},
}
OTHER: dict[str, Any] = {  # KAPPA's title page read as another version: identified title and year, the printed people
    "version": "other",
    "names": PUBLISHED["names"],
    "title": "Lattice models of granular flow",
    "year": 2003,
    "byline_quote": PUBLISHED["byline_quote"],
}
PREPRINT: dict[str, Any] = {  # MU's preprint naming the identified people, one spelled with an umlaut
    "version": "other",
    "names": [{"family": "Muller", "given": "Miriam"}, {"family": "Moser", "given": "Maximilian"}],
    "title": "Surrogates for granular mixing",
    "year": 2022,
    "byline_quote": TITLE_PAGE | {"quote": "Miriam Müller1, Maximilian Moser2"},
}

type _Texts = Mapping[str, text.PageTexts]
TEXTS: _Texts = MappingProxyType({key: texts(key) for key in PAGES})


def correct(value: dict[str, Any], **changes: object) -> dict[str, Any]:
    """Return the metadata candidate that submits the bundle with the changes."""
    return {"item": "metadata.bibliography", "action": "correct", "value": value | changes}


def _variant(change: Callable[[dict[str, Any]], object]) -> store.Project:
    """Return the project with ALPHA's record changed in its JSON data."""
    data = PROJECT.works[ALPHA].model_dump(mode="json")
    change(data)
    return dataclasses.replace(PROJECT, works={**PROJECT.works, ALPHA: schema.Work.model_validate(data)})


def _judge(candidate: dict[str, Any], key: str = ALPHA, project: store.Project = PROJECT, given: _Texts = TEXTS) -> model.Gated | model.Refused:
    found = manifest.build_manifest(project, key, texts(key))
    return gate.gate(project, found, model.Candidate.model_validate(candidate), given, layouts={}, run="run-1", group="g1")


def _gated(candidate: dict[str, Any], key: str = ALPHA, project: store.Project = PROJECT, given: _Texts = TEXTS) -> model.Gated:
    result = _judge(candidate, key, project, given)
    assert isinstance(result, model.Gated), result
    return result


def _refused(candidate: dict[str, Any], key: str = ALPHA, project: store.Project = PROJECT, given: _Texts = TEXTS) -> str:
    result = _judge(candidate, key, project, given)
    assert isinstance(result, model.Refused), result
    return "; ".join(result.reasons)


def test_statements_are_kept_with_their_quotes_added_or_confirmed_absent() -> None:
    kept = _gated({"item": "claims.result", "action": "keep", "quotes": [MASS, LEARNS]}).value
    assert isinstance(kept, dict)
    assert (kept["text"], kept["locator"]["status"], kept["locator"]["page"], len(kept["supporting"])) == ("Mass is conserved", "verified", 1, 1)
    added = _gated({"item": "claims.limit", "action": "add", "value": {"text": "Drifts slowly"}, "quotes": [UPDATE]}).value
    assert isinstance(added, dict)
    assert added["text"] == "Drifts slowly"
    assert _gated({"item": "claims.limit", "action": "keep", "search": "Sections 1 to 5 name no limit"}).value is None


@pytest.mark.parametrize(
    ("candidate", "value"),
    [
        ({"item": "matrix.cells.mass", "action": "correct", "value": {"code": "?", "label": "Masse"}, "search": "s", "readings": [1, 2]}, "?"),
        ({"item": "matrix.cells.mass", "action": "keep", "quotes": [MASS]}, "R"),
        ({"item": "matrix.cells.energy", "action": "add", "value": {"code": chr(0x2013)}, "search": "no energy model"}, chr(0x2013)),
    ],
)
def test_a_cell_is_kept_with_a_quote_or_set_to_an_absence_with_a_search(candidate: dict[str, Any], value: str) -> None:
    result = _gated(candidate).value
    assert isinstance(result, dict)
    assert result["code"] == value


@pytest.mark.parametrize(
    "candidate",
    [
        {"item": "implementations[B1]", "action": "keep", "quotes": [UPDATE], "premise": PREMISE},
        {"item": "implementations[B1]", "action": "correct", "value": IMPLEMENTATION | FREE_TEXT, "quotes": [UPDATE]},
        {"item": "relations[r1]", "action": "keep", "quotes": [PREMISE]},
        {"item": "application_evidence[e1]", "action": "correct", "value": {"role": "Test", "description": "Drum"}, "quotes": [LEARNS, DRUM]},
        {"item": "@rig:described_by", "action": "keep", "quotes": [DRUM]},
        {"item": "@rig:work_links[l1]", "action": "correct", "value": {"role": "describes", "reason": "drum rig"}, "quotes": [DRUM]},
        {"item": "@rig:product.setup", "action": "keep", "quotes": [DRUM]},
        {"item": "@rig:work_links+a0", "action": "reject", "reason": "the rig is named once already"},
        {"item": "relations", "action": "keep"},
    ],
)
def test_one_candidate_per_kind_is_gated(candidate: dict[str, Any]) -> None:
    result = _gated(candidate)
    assert (result.item, result.binding, len(result.ref)) == (candidate["item"], checks.binding(texts(ALPHA)), 64)


TITLE_BLOCK = "Some unidentified paper title with several words\nEve Epsilon\narXiv:2101.00002v1 [cs.LG]\ndoi: 10.1000/x"
IDENTIFIED = (f"{TITLE_BLOCK}\nReceived 2020\nAbstract\nWe extend Lattice Models of Granular Flow to sand.",)  # another title in the abstract
IDENTIFIED += ("Short Alias Title\nPreprint doi: 10.1000/x, received 2021\nThe method.\nReferences\n[1] M. Other, Another paper, doi 10.1000/y",)
IDENTIFIED += ("Appendix A\nData: doi 10.1000/w",)  # after the reference list of page 2
_ROWS = {  # EPSILON's pinned rows: title, authors, DOI, locations and type
    "W5": ("Some unidentified paper title with several words", ["Eve Epsilon"], "10.1000/x", [], "article"),
    "W7": ("Short Alias Title", ["Eve Epsilon"], None, ["https://arxiv.org/pdf/2101.00002v1.pdf"], "preprint"),  # the short title of page 2
    "W8": ("A Completely Renamed Journal Version", ["Eve Epsilon"], "10.1000/z", ["https://arxiv.org/abs/2101.00002"], "article"),
    "W9": ("Some unidentified paper title with several words", ["Max Other"], None, [], "article"),  # same title, another byline
    "W6": ("Another paper", ["Eve Epsilon"], "10.1000/y", [], "article"),  # cited on page 2
    "W4": ("A Mirrored Version", ["Eve Epsilon"], None, ["https://example.net/arxiv.org/abs/2101.00002"], "article"),  # no arXiv host
    "W3": ("Lattice Models of Granular Flow", ["Kurt Epsilon"], None, [], "article"),  # the paper page 1's abstract cites, a shared surname
    "W2": ("Sand Flow Measurements", ["Eve Epsilon"], "10.5281/zenodo.1", [], "dataset"),  # the record of the paper's data
}
_PINNED = [
    {"source": "openalex", "id": key, "doi": doi, "title": title, "authors": authors, "locations": locations, "type": kind, "doi_refused": None}
    for key, (title, authors, doi, locations, kind) in _ROWS.items()
]
BYLINE_E = {"page": 1, "place": "Title block", "quote": "Eve Epsilon"}
ARXIV_E = {"page": 1, "place": "Title block", "quote": "arXiv:2101.00002v1 [cs.LG]"}
DOI_E = {"page": 1, "place": "Title block", "quote": "doi: 10.1000/x"}
ALIAS = {"page": 2, "place": "Running head", "quote": "Short Alias Title"}
CITED = {"page": 2, "place": "References", "quote": "doi 10.1000/y"}
RUNNING_DOI = {"page": 2, "place": "Running head", "quote": "Preprint doi: 10.1000/x"}  # the DOI on a later page
RECEIVED = {"page": 2, "place": "Running head", "quote": "received 2021"}
RECEIPT = {"page": 1, "place": "Title block", "quote": "Received 2020"}  # a date of the review history
ABSTRACT_TITLE = {"page": 1, "place": "Abstract", "quote": "Lattice Models of Granular Flow"}
APPENDIX = {"page": 3, "place": "Appendix", "quote": "Data: doi 10.1000/w"}  # a page after the reference heading
PDF_ONLY = {
    "branch": "pdf",
    "title": TITLE["quote"],
    "names": [{"family": "Epsilon", "given": "Eve"}],
    "year": None,
    "title_quote": TITLE,
    "byline_quote": BYLINE_E,
}


def _identity(value: dict[str, Any], pages: tuple[str, ...] = IDENTIFIED) -> model.Gated | model.Refused:
    """Judge an identity proposal on EPSILON with its pinned rows and the page texts (by default those that print its identifiers)."""
    project = dataclasses.replace(PROJECT, works=dict(PROJECT.works))
    data = PROJECT.works[EPSILON].model_dump(mode="json")
    data["metadata"]["identification"] = {"reason": "title search: no candidate passes", "candidates": _PINNED}
    project.works[EPSILON] = schema.Work.model_validate(data)
    given = text.PageTexts(SHA[EPSILON], pages, BINDING.extractor, "f" * 64)
    found = manifest.build_manifest(project, EPSILON, given, "metadata")
    candidate = model.Candidate.model_validate({"item": "identity", "action": "propose_identity", "value": value})
    return gate.gate(project, found, candidate, {EPSILON: given}, layouts={}, run="run-1", group="g1")


@pytest.mark.parametrize(
    ("value", "link"),
    [
        ({"branch": "select", "candidate": "W5", "title_quote": TITLE, "byline_quote": BYLINE_E}, None),
        (  # a later page's alias beside an arXiv id on page 1 that the row's PDF location names, version and suffix dropped
            {"branch": "select", "candidate": "W7", "title_quote": ALIAS, "identifier": "arXiv:2101.00002", "identifier_quote": ARXIV_E}
            | {"byline_quote": BYLINE_E},
            "arxiv:2101.00002 names W7",
        ),
        (
            {"branch": "select", "candidate": "W5", "identifier": "10.1000/X", "identifier_quote": DOI_E, "byline_quote": BYLINE_E},
            "10.1000/x names W5",
        ),
        (
            {"branch": "select", "candidate": "W8", "identifier": "arXiv:2101.00002", "identifier_quote": ARXIV_E, "byline_quote": BYLINE_E},
            "arxiv:2101.00002 names W8",  # a changed title, linked by the arXiv id among the row's locations
        ),
        ({"branch": "lookup", "lookup": "doi", "identifier": "10.1000/x", "identifier_quote": DOI_E}, None),
        ({"branch": "lookup", "lookup": "arxiv", "identifier": "2101.00002v1", "identifier_quote": ARXIV_E}, None),
        (PDF_ONLY, None),
    ],
    ids=["select", "linked-later-page-alias", "quoted-doi", "changed-title-link", "lookup-doi", "lookup-arxiv", "pdf-unknown-year"],
)
def test_an_identity_proposal_of_each_branch_is_gated_with_its_evidence(value: dict[str, Any], link: str | None) -> None:
    result = _identity(value)
    assert isinstance(result, model.Gated), result
    assert isinstance(result.value, dict)
    evidence = result.value["identity"]
    assert result.value["proposal"] == value
    assert (evidence is None) == (value["branch"] == "lookup")
    if isinstance(evidence, dict):  # the verified locators, the link, the binding and the ref the identification keeps
        assert (evidence["branch"], evidence["link"], evidence["binding"], evidence["run"], evidence["ref"]) == (
            value["branch"],
            link,
            result.binding and result.binding.model_dump(mode="json"),
            "run-1",
            result.ref,
        )
        assert isinstance(evidence["byline"], dict)
        assert evidence["byline"]["status"] in {"verified", "verified_normalized"}


@pytest.mark.parametrize(
    ("value", "reason"),
    [
        ({"branch": "lookup", "lookup": "doi", "identifier": "10.1000/y", "identifier_quote": CITED}, "before a reference heading"),
        ({"branch": "select", "candidate": "W9", "title_quote": TITLE, "byline_quote": BYLINE_E}, "names none of the authors"),
        ({"branch": "select", "candidate": "W6", "title_quote": TITLE, "byline_quote": BYLINE_E}, "no title quote prints the candidate's"),
        (
            {"branch": "select", "candidate": "W5", "title_quote": TITLE, "identifier": "arXiv:2101.00002", "identifier_quote": ARXIV_E}
            | {"byline_quote": BYLINE_E},
            "does not name the candidate W5",  # a printed id of another row
        ),
        ({"branch": "select", "candidate": "W404", "title_quote": TITLE, "byline_quote": BYLINE_E}, "no offered candidate"),
        ({"branch": "lookup", "lookup": "doi", "identifier": "10.1000/q", "identifier_quote": DOI_E}, "printed as a whole token"),
        ({"branch": "lookup", "lookup": "doi", "identifier": "2101.00002", "identifier_quote": ARXIV_E}, "a doi lookup names arxiv"),
        (PDF_ONLY | {"year": 2020, "year_quote": BYLINE_E}, "no four-digit year printed"),
        (PDF_ONLY | {"names": [{"family": "Epsilon", "given": "Eve"}, {"family": "Other"}]}, "does not show the names"),
        (PDF_ONLY | {"names": [{"family": "Epsilon", "given": "Max"}]}, "does not show the names"),  # a given name the byline lacks
        (PDF_ONLY | {"title": ABSTRACT_TITLE["quote"], "title_quote": ABSTRACT_TITLE}, "must stand in the title block of page 1"),
        ({"branch": "select", "candidate": "W5", "byline_quote": BYLINE_E}, "select needs a title or an identifier quote"),
        ({"branch": "lookup", "lookup": "doi", "identifier": "10.1000/w", "identifier_quote": APPENDIX}, "after the reference heading on page 2"),
        (
            {"branch": "select", "candidate": "W7", "title_quote": ALIAS, "byline_quote": BYLINE_E},
            "the title quote stands on page 2, not on the title page 1",
        ),
        (
            {"branch": "select", "candidate": "W5", "identifier": "10.1000/x", "identifier_quote": RUNNING_DOI, "byline_quote": BYLINE_E},
            "nor does an identifier quoted on page 1",  # an identifier on a later page still needs the title
        ),
        (
            {"branch": "select", "candidate": "W4", "title_quote": TITLE, "identifier": "arXiv:2101.00002", "identifier_quote": ARXIV_E}
            | {"byline_quote": BYLINE_E},
            "does not name the candidate W4",  # an arXiv path on another host is no arXiv location
        ),
        (PDF_ONLY | {"title": "Short Alias Title", "title_quote": ALIAS}, "the title quote stands on page 2, not on the title page 1"),
        (PDF_ONLY | {"year": 2021, "year_quote": RECEIVED}, "the year quote does not stand on the title page 1"),
        ({"branch": "lookup", "lookup": "title", "title": "Some unidentified paper title", "title_quote": TITLE}, "queries its title quote exactly"),
        ({"branch": "select", "candidate": "W5", "title_quote": TITLE, "byline_quote": BYLINE_E, "year": None}, "select takes only"),
        ({name: value for name, value in PDF_ONLY.items() if name != "year"}, "pdf needs its year, null when none is evidenced"),
        (  # the title of a paper the abstract cites, beside a shared surname
            {"branch": "select", "candidate": "W3", "title_quote": ABSTRACT_TITLE, "byline_quote": BYLINE_E},
            "the title quote and after it the byline quote must stand in the title block of page 1",
        ),
    ],
    ids=[
        "reference-doi",
        "same-title-wrong-byline",
        "unrelated-publication",
        "conflicting-id",
        "not-offered",
        "id-not-printed",
        "id-of-another-kind",
        "year-not-printed",
        "byline-short-of-a-family",
        "pdf-invented-given-name",
        "pdf-title-from-the-abstract",
        "select-without-title-or-id",
        "after-the-reference-list",
        "unlinked-later-page-alias",
        "later-page-identifier-without-title",
        "arxiv-path-on-another-host",
        "pdf-title-off-the-title-page",
        "pdf-year-off-the-title-page",
        "title-lookup-other-than-its-quote",
        "null-field-of-another-branch",
        "pdf-without-its-year",
        "select-title-from-the-abstract",
    ],
)
def test_an_identity_proposal_without_evidence_is_refused(value: dict[str, Any], reason: str) -> None:
    result = _identity(value)
    assert isinstance(result, model.Refused), result
    assert reason in "; ".join(result.reasons)


@pytest.mark.parametrize(
    ("value", "page", "reason"),
    [
        (  # the quote stops inside a longer DOI of the page, which prints the short one elsewhere
            {"branch": "lookup", "lookup": "doi", "identifier": "10.1000/x", "identifier_quote": DOI_E},
            "doi: 10.1000/x-extra\nSee also 10.1000/x",
            "printed as a whole token in its quote and its page",
        ),
        (
            {"branch": "lookup", "lookup": "title", "title": "Flow Notes, eve@example.org"}
            | {"title_quote": {"page": 1, "place": "Title", "quote": "Flow Notes, eve@example.org"}},
            "Flow Notes, eve@example.org",
            "holds no e-mail address, URL or phone number",
        ),
        (
            {"branch": "lookup", "lookup": "doi", "identifier": "10.1000/eve@example.org"}
            | {"identifier_quote": {"page": 1, "place": "Title block", "quote": "doi: 10.1000/eve@example.org"}},
            "doi: 10.1000/eve@example.org",
            "holding an e-mail address or a URL",
        ),
        (  # a DOI page 1 prints without its label, as running text cites one
            {"branch": "select", "candidate": "W5", "identifier": "10.1000/x", "byline_quote": BYLINE_E}
            | {"identifier_quote": {"page": 1, "place": "Title block", "quote": "Published as 10.1000/x"}},
            "Published as 10.1000/x",
            "nor does an identifier quoted on page 1",
        ),
        (PDF_ONLY, TITLE_BLOCK, "prints no abstract or section heading"),
        (PDF_ONLY, f"Eve Epsilon\n{TITLE['quote']}\nAbstract\nWe study sand.", "the title quote and after it the byline quote"),
        (  # a version link whose byline the page prints only below its abstract
            {"branch": "select", "candidate": "W5", "identifier": "10.1000/x", "identifier_quote": DOI_E, "byline_quote": BYLINE_E},
            f"{TITLE['quote']}\ndoi: 10.1000/x\nAbstract\nWe study sand.",
            "the byline quote must stand in the title block of page 1",
        ),
        (  # an unlabelled whole DOI and a labelled one cut from a longer DOI in one quote: no stamp
            {"branch": "select", "candidate": "W5", "identifier": "10.1000/x", "byline_quote": BYLINE_E}
            | {"identifier_quote": {"page": 1, "place": "Title block", "quote": "See also 10.1000/x doi: 10.1000/x"}},
            f"{TITLE['quote']}\nEve Epsilon\nSee also 10.1000/x\ndoi: 10.1000/x-extra\nAbstract\nWe study sand.",
            "nor does an identifier quoted on page 1 with its label link it",
        ),
        (
            {"branch": "lookup", "lookup": "title", "title": "Flow Notes, eve\N{FULLWIDTH COMMERCIAL AT}example.org"}
            | {"title_quote": {"page": 1, "place": "Title", "quote": "Flow Notes, eve\N{FULLWIDTH COMMERCIAL AT}example.org"}},
            "Flow Notes, eve\N{FULLWIDTH COMMERCIAL AT}example.org",
            "holds no e-mail address, URL or phone number",
        ),
        (  # the labelled DOI of the paper's data names a row of no publication type: no link
            {"branch": "select", "candidate": "W2", "identifier": "10.5281/zenodo.1", "byline_quote": BYLINE_E}
            | {"identifier_quote": {"page": 1, "place": "Title block", "quote": "doi: 10.5281/zenodo.1"}},
            f"{TITLE['quote']}\nEve Epsilon\ndoi: 10.5281/zenodo.1\nAbstract\nWe study sand.",
            "nor does an identifier quoted on page 1 with its label link it",
        ),
    ],
    ids=[
        "doi-cut-beside-a-whole-one",
        "title-with-an-e-mail",
        "doi-with-an-e-mail",
        "unlabelled-doi",
        "pdf-without-heading",
        "pdf-byline-first",
        "linked-byline-below-the-abstract",
        "stamp-cut-from-a-longer-doi",
        "title-with-a-fullwidth-at",
        "labelled-doi-of-a-dataset-row",
    ],
)
def test_an_identity_proposal_is_refused_by_the_page_around_its_quotes(value: dict[str, Any], page: str, reason: str) -> None:
    result = _identity(value, (f"{page}\nEve Epsilon",))
    assert isinstance(result, model.Refused), result
    assert reason in "; ".join(result.reasons)


def test_a_pdf_identity_takes_no_year_from_a_date_of_the_review_history() -> None:
    result = _identity(PDF_ONLY | {"year": 2020, "year_quote": RECEIPT})
    assert isinstance(result, model.Gated), result  # not refused as a whole: the year stays null
    assert isinstance(result.value, dict)
    assert (result.value["identity"]["year"], result.value["identity"]["title"] is not None) == (None, True)


@pytest.mark.parametrize(
    ("page", "quote", "kept"),
    [
        ("Abstract\nWe use the 1998 dataset.", "We use the 1998 dataset", None),  # a year the abstract names dates no document
        ("Journal of Flow 12 (1998) 1-10\nAbstract\nWe study sand.", "Journal of Flow 12 (1998) 1-10", "Journal of Flow 12 (1998) 1-10"),
        ("Abstract\nWe study sand.\n\N{COPYRIGHT SIGN} 1998 Elsevier", "\N{COPYRIGHT SIGN} 1998 Elsevier", "\N{COPYRIGHT SIGN} 1998 Elsevier"),
        # a marker on another line of the quote dates no year: the year's own line is judged
        (
            "Abstract\nWe study sand.\n\N{COPYRIGHT SIGN} Elsevier\nWe use the 1998 dataset.",
            "\N{COPYRIGHT SIGN} Elsevier\nWe use the 1998 dataset",
            None,
        ),
        ("\N{COPYRIGHT SIGN} Elsevier\nReceived 1998\nAbstract\nWe study sand.", "\N{COPYRIGHT SIGN} Elsevier\nReceived 1998", None),
        # a review-history date wrapped before its year: the marker anywhere in the quote or on the line above the year
        ("Received 12 May\n1998\nAbstract\nWe study sand.", "Received 12 May\n1998", None),
        ("Received 12 May\n1998\nAbstract\nWe study sand.", "1998", None),
    ],
    ids=[
        "abstract-dataset",
        "title-block-journal-line",
        "copyright-line-below-the-abstract",
        "marker-on-another-line-of-the-quote",
        "receipt-on-the-year-line",
        "receipt-wrapped-in-the-quote",
        "receipt-wrapped-above-the-quoted-year",
    ],
)
def test_a_pdf_identity_keeps_a_year_only_where_its_quote_dates_the_document(page: str, quote: str, kept: str | None) -> None:
    value = PDF_ONLY | {"year": 1998, "year_quote": {"page": 1, "place": "Title page", "quote": quote}}
    result = _identity(value, (f"{TITLE['quote']}\nEve Epsilon\n{page}",))
    assert isinstance(result, model.Gated), result  # never refused for it: without evidence the year stays null
    assert isinstance(result.value, dict)
    assert (result.value["identity"]["year"] or {}).get("quote") == kept


def test_a_pdf_identity_takes_no_year_from_its_title_beside_a_publication_marker() -> None:
    title = {"page": 1, "place": "Title block", "quote": "A study of the 1998 dataset"}  # the year inside the title quote
    year = {"page": 1, "place": "Title block", "quote": "Published: A study of the 1998 dataset"}
    value = PDF_ONLY | {"title": title["quote"], "title_quote": title, "year": 1998, "year_quote": year}
    result = _identity(value, (f"{year['quote']}\nEve Epsilon\nAbstract\nWe study sand.",))
    assert isinstance(result, model.Gated), result
    assert isinstance(result.value, dict)
    assert result.value["identity"]["year"] is None


def test_a_pdf_identity_takes_its_title_page_as_the_first_page_with_text() -> None:
    moved = {"page": 2, "place": "Title block"}
    value = PDF_ONLY | {"title_quote": TITLE | moved, "byline_quote": BYLINE_E | moved}
    assert isinstance(_identity(value, ("", IDENTIFIED[0])), model.Gated)  # a blank cover before the title page


SELECTED = {"branch": "select", "candidate": "W5", "title_quote": TITLE, "byline_quote": BYLINE_E}
CAPITAL_E = {"page": 1, "place": "Title block", "quote": "EVE EPSILON"}
GLUED_E = {"page": 1, "place": "Title block", "quote": "Eve Epsilona"}
HIGHLIGHT = "• The surrogate captures complex particle dynamics in a high-energy ball mill."  # Garrido Nuñez's, repaired
GUTTER = "\n7\na Department of Marine System Engineering, Graduate School of Engineering, Osaka Metropolitan\n"  # Higaki's
FIGURE = "Applications\nInteractive Control\nFig. 1. We propose a unified transformer-based neural simulator for Lagrangian particle dynamics."
ACM = (  # Wang's ACM author run, EVE EPSILON its last entry: marks after the names, the comma split onto the next line or kept
    "MINGHAO GUO\N{ASTERISK OPERATOR}\n, University of British Columbia, Canada\nHENG ZHANG\N{ASTERISK OPERATOR}\N{DAGGER}\n"
    ", MIT CSAIL, USA\nEVE EPSILON, University of British Columbia, Canada"
)
COVER = (  # Al-Shemmeri's thesis cover, the whole first page
    "A Data Driven Approach to\nProcess & Product Simulations\nof Coffee Roasting\nA thesis by\nMark Al-Shemmeri\nA thesis submitted to the\n"
    "University of Birmingham\nfor the degree of\nDOCTOR OF ENGINEERING\nFormulation Engineering\nSchool of Chemical Engineering\n"
    "College of Engineering and Physical Sciences\nUniversity of Birmingham\nJuly 2024"
)
THESIS = {
    "branch": "pdf",
    "title": "A Data Driven Approach to Process & Product Simulations of Coffee Roasting",
    "names": [{"family": "Al-Shemmeri", "given": "Mark"}],
    "year": 2024,
    "title_quote": {"page": 1, "place": "Cover", "quote": "A Data Driven Approach to\nProcess & Product Simulations\nof Coffee Roasting"},
    "byline_quote": {"page": 1, "place": "Cover", "quote": "Mark Al-Shemmeri"},
    "year_quote": {"page": 1, "place": "Cover", "quote": "July 2024"},
}
NO_BLOCK, OUTSIDE = "prints no abstract or section heading", "must stand in the title block of page 1"
AFFILIATED = f"{TITLE['quote']}\nEve Epsilona\naDepartment of Engineering\nAbstract\nWe study sand."  # the mark "a" on its line alone
DATED = PDF_ONLY | {"year": 2024, "year_quote": {"page": 1, "place": "Abstract", "quote": "Dataset from 2024"}}  # an unmarked year
ABOVE = "Actual Paper Title\nActual Author"  # a page's own title and byline, above a heading-like line
ABSTRACTED = f"{TITLE['quote']}\nEve Epsilon\nDataset from 2024"  # title, byline and year of an abstract's text


@pytest.mark.parametrize(
    ("value", "page", "reason"),
    [
        (  # the byline below a letter-spaced heading, which ends the block before a later abstract
            SELECTED,
            f"{TITLE['quote']}\nG R A P H I C A L  A B S T R A C T\nEve Epsilon\nAbstract\nWe study sand.",
            OUTSIDE,
        ),
        (SELECTED, f"{TITLE['quote']}\nE L S E V I E R\nEve Epsilon\nAbstract\nWe study sand.", None),  # letter-spaced, no heading
        (SELECTED, f"{TITLE['quote']}\nEve Epsilon\nHighlights of the mill follow.\n{HIGHLIGHT}", NO_BLOCK),  # heading-like alone: no block
        # a front-matter line makes no block either: the year of a Background section above it stays outside (review t4100, 1)
        (DATED, f"{TITLE['quote']}\nEve Epsilon\nBackground\nDataset from 2024\nHighlights\nText", NO_BLOCK),
        # a heading-like line above an abstract's title, byline and year ends the block that the later abstract would end
        (DATED, f"{ABOVE}\nA B S T R A C T:\n{ABSTRACTED}\nAbstract\nWe study sand.", OUTSIDE),
        (DATED, f"{ABOVE}\n10 Abstract\n{ABSTRACTED}\nAbstract\nWe study sand.", OUTSIDE),  # after a line number
        (DATED, f"{ABOVE}\nHighlights of the mill follow.\n{ABSTRACTED}\nAbstract\nWe study sand.", OUTSIDE),
        # every byline occurrence up to the abstract still shows the names: below Highlights a blank line splits one (review t4115, 3)
        (PDF_ONLY, f"{TITLE['quote']}\nEve Epsilon\nHighlights\nEve\n\nEpsilon\nAbstract", "does not show the names"),
        (SELECTED | {"byline_quote": GLUED_E}, AFFILIATED, "names none of the authors"),  # a selection's marks from its quote alone
        (PDF_ONLY | {"byline_quote": GLUED_E}, AFFILIATED, None),  # a PDF-only identity's marks from its page
    ],
    ids=[
        "byline-below-a-letter-spaced-heading",
        "letter-spaced-other-word",
        "highlights-sentence",
        "highlights-line-below-a-background-section",
        "spaced-heading-with-a-colon-before-a-heading",
        "numbered-heading-like-line-before-a-heading",
        "highlights-sentence-before-a-heading",
        "byline-split-below-a-highlights-line",
        "glued-letter-of-an-affiliation-line",
        "pdf-glued-letter-of-an-affiliation-line",
    ],
)
def test_a_title_block_ends_at_front_matter_without_changing_marks_or_byline_refusals(value: dict[str, Any], page: str, reason: str | None) -> None:
    result = _identity(value, (page,))
    if reason is not None:
        assert isinstance(result, model.Refused), result
        assert reason in "; ".join(result.reasons)
        return
    assert isinstance(result, model.Gated), result


@pytest.mark.parametrize(
    "heading",
    ["H I G H L I G H T S", "Highlights", "Graphical abstract", "Article info:", "10 Abstract"],
    ids=["letter-spaced-heading", "highlights-line", "graphical-abstract-line", "article-info-line", "numbered-heading-like-line"],
)
def test_a_pdf_identity_takes_no_unmarked_year_from_below_its_title_block(heading: str) -> None:
    result = _identity(DATED, (f"{TITLE['quote']}\nEve Epsilon\n{heading}\nDataset from 2024\nAbstract\nWe study sand.",))
    assert isinstance(result, model.Gated), result  # title and byline stand in the block, which the heading ends above the year's line
    assert isinstance(result.value, dict)
    assert result.value["identity"]["year"] is None


@pytest.mark.parametrize(
    ("value", "page"),
    [
        (THESIS, COVER),
        (SELECTED | {"byline_quote": CAPITAL_E}, f"{TITLE['quote']}\n{ACM}\n{FIGURE}"),
        (SELECTED, f"1\n1 {TITLE['quote']}\n2 Eve Epsilon{GUTTER}12\n13 Abstract\n14 This research enhances graph neural network"),
    ],
    ids=["thesis-cover", "acm-author-run", "heading-after-a-line-number"],
)
def test_a_first_page_without_an_abstract_or_section_heading_has_no_title_block(value: dict[str, Any], page: str) -> None:
    result = _identity(value, (page,))  # whatever else the page prints, the code cannot decide it cleanly
    assert isinstance(result, model.Refused), result
    assert NO_BLOCK in "; ".join(result.reasons)


def test_an_identity_proposal_takes_its_quotes_only_in_its_value() -> None:
    candidate = {"item": "identity", "action": "propose_identity", "value": IDENTITY, "quotes": [TITLE]}
    assert "surplus evidence" in _refused(candidate, EPSILON)


def test_the_binding_is_that_of_the_cited_pdf_whose_page_texts_must_be_given() -> None:
    proposal = {"item": "identity", "action": "propose_identity", "value": IDENTITY}
    assert _gated(proposal, EPSILON).binding == checks.binding(texts(EPSILON))
    assert "its record names" in _refused(proposal, EPSILON, given={EPSILON: texts(EPSILON, SHA[ALPHA])})  # under ALPHA's PDF
    assert "no page texts" in _refused({"item": "relations", "action": "keep"}, given={BETA: texts(BETA)})


def test_a_kept_relation_keeps_its_endpoints_and_its_cited_quote_only_located_again_on_the_target_pdf() -> None:
    value = _gated({"item": "relations[r2]", "action": "keep", "quotes": [PREMISE]}).value
    assert isinstance(value, dict)
    assert value["legacy"]["from_implementation"] == "B2"
    kept = _gated({"item": "relations[r1]", "action": "keep", "quotes": [PREMISE]}).value
    assert isinstance(kept, dict)
    assert (kept["cited"]["quote"], kept["cited"]["source"]) == (CONTACT["quote"], {"artifact": "pdf", "ref": f"{BETA}.pdf"})
    wrong = {"status": "unverified", "source": {"artifact": "pdf", "ref": "wrong.pdf"}, "quote": CONTACT["quote"], "place": "Abstract"}
    project = _variant(lambda data: data["relations"][0].update(cited=wrong))  # no page
    record, audit = _materialize({"item": "relations[r1]", "action": "keep", "quotes": [PREMISE]}, "relations[r1]", project)
    assert record.relations[0].cited is None
    assert ("relations[r1].cited", "corrected", wrong | {"page": None}) in [(entry.field, entry.action, entry.previous) for entry in audit]


def test_additions_keep_their_proposal_and_get_provisional_ids() -> None:
    relation = _gated(
        {"item": "relations+a3", "action": "add", "value": {"role": "uses", "target": BETA, "detail": "d"}, "quotes": [PREMISE], "cited": CONTACT}
    )
    assert isinstance(relation.value, dict)
    assert (relation.value["id"], relation.value["cited"]["page"]) == ("r3", 1)
    link = _gated({"item": "@rig:work_links+a0", "action": "add", "value": {"role": "uses", "reason": "same rig"}, "quotes": [DRUM]}).value
    assert isinstance(link, dict)
    assert (link["id"], link["work"]) == ("l2", ALPHA)
    added = _gated({"item": "implementations", "action": "add", "proposal": "n1", "value": IMPLEMENTATION, "quotes": [UPDATE]})
    assert isinstance(added.value, dict)
    assert (added.candidate.proposal, added.value["legacy_id"]) == ("n1", f"{ALPHA}-n1")
    identity = _gated({"item": "identity", "action": "propose_identity", "value": IDENTITY}, EPSILON)
    assert identity.value == {"proposal": IDENTITY, "identity": None}


@pytest.mark.parametrize(
    ("candidate", "reason"),
    [
        ({"item": "claims.missing", "action": "keep"}, "is no item of the manifest"),
        ({"item": "implementations[B1]", "action": "correct", "value": IMPLEMENTATION | {"physics": ["X"]}, "quotes": [UPDATE]}, "unknown physics"),
        (
            {
                "item": "relations[r1]",
                "action": "correct",
                "value": {"role": "cites", "target": "2030_None_Work", "detail": "d"},
                "quotes": [PREMISE],
            },
            "no other work",
        ),
        (
            {"item": "relations+a3", "action": "add", "value": {"role": "uses", "target": BETA, "detail": "d"}, "quotes": [PREMISE], "cited": MASS},
            "cited",
        ),
        (
            {
                "item": "relations[r1]",
                "action": "correct",
                "value": {"role": "cites", "target": GAMMA, "detail": "d"},
                "quotes": [PREMISE],
                "cited": CONTACT,
            },
            "no page texts",
        ),
        ({"item": "implementations[B1]", "action": "remove"}, "endpoint of relation r2"),
        (
            {"item": "claims.result", "action": "keep", "quotes": [MASS | {"quote": "The model conserves the momentum of every particle."}]},
            "not accepted",
        ),
        ({"item": "@rig:work_links[l1]", "action": "keep", "quotes": [DRUM, LEARNS]}, "surplus"),
        ({"item": "implementations[B1]", "action": "keep", "quotes": [UPDATE]}, "premise"),
        ({"item": "claims.result", "action": "keep"}, "no primary quote"),
        ({"item": "matrix.cells.mass", "action": "keep", "quotes": [MASS], "readings": [1]}, "reading 1 (code) differs"),
        ({"item": "claims.result", "action": "remove", "value": {"text": "x"}}, "carries no value"),
        ({"item": "relations", "action": "correct", "value": {"role": "uses", "target": BETA, "detail": "d"}}, "does not fit"),
        ({"item": "relations+a3", "action": "correct", "value": {"role": "uses", "target": BETA, "detail": "d"}}, "does not fit"),
    ],
)
def test_candidates_are_refused_with_their_reason(candidate: dict[str, Any], reason: str) -> None:
    assert reason in _refused(candidate)


def test_a_selected_reading_must_equal_the_effective_value_as_json() -> None:
    project = _variant(lambda data: data["alternatives"].append({"field": "relations[r1].citing.page", "value": True, "source": GRAPH}))
    candidate = {"item": "relations[r1]", "action": "keep", "quotes": [MASS], "readings": [5]}  # MASS stands on page 1, and True == 1
    assert "reading 5 (value) differs" in _refused(candidate, project=project)


@pytest.mark.parametrize("endpoint", ["B1", ""])  # the owner's own implementation instead of the target's; an empty one
def test_an_endpoint_that_is_no_implementation_of_its_side_is_refused(endpoint: str) -> None:
    project = _variant(lambda data: data["relations"][1]["legacy"].update(from_implementation=endpoint))
    result = _judge({"item": "relations[r2]", "action": "keep", "quotes": [PREMISE]}, project=project)
    assert isinstance(result, model.Refused)
    assert result.reasons == [f"relation r2: from_implementation {endpoint!r} is no implementation of the target"]


def test_the_removal_of_an_implementation_a_relation_of_another_work_names_is_refused() -> None:
    assert "endpoint of relation r2" in _refused({"item": "implementations[B2]", "action": "remove"}, BETA)


# ---------------------------------------------------------------- the metadata pass
def _bundle(candidate: dict[str, Any], key: str = KAPPA, project: store.Project = PROJECT, given: _Texts = TEXTS) -> model.Gated | model.Refused:
    found = manifest.build_manifest(project, key, given.get(key), "metadata")
    return gate.gate(project, found, model.Candidate.model_validate(candidate), given, layouts={}, run="run-1", group="g1")


def _bundle_reasons(candidate: dict[str, Any], key: str = KAPPA, project: store.Project = PROJECT, given: _Texts = TEXTS) -> str:
    result = _bundle(candidate, key, project, given)
    assert isinstance(result, model.Refused), result
    return "; ".join(result.reasons)


def _printed(key: str, old: str, new: str) -> _Texts:
    """Return the page texts with a passage of the work's first page printed otherwise."""
    first = PAGES[key][0]
    assert old in first
    return {**TEXTS, key: text.PageTexts(SHA[key], (first.replace(old, new), *PAGES[key][1:]), BINDING.extractor, "f" * 64)}


def _decided(result: model.Gated | model.Refused, reason: str | None) -> None:
    """Assert the result gated when no reason is expected, else refused with that reason."""
    if reason is None:
        assert isinstance(result, model.Gated), result
    else:
        assert isinstance(result, model.Refused), result
        assert reason in "; ".join(result.reasons)


def _with(key: str, **fields: object) -> store.Project:
    """Return the project with metadata fields of a work replaced."""
    data = PROJECT.works[key].model_dump(mode="json")
    data["metadata"] |= fields
    return dataclasses.replace(PROJECT, works={**PROJECT.works, key: schema.Work.model_validate(data)})


def _page_two(quote: dict[str, Any] | None) -> dict[str, Any] | None:
    return None if quote is None else quote | {"page": 2}


def test_a_published_bundle_is_gated_with_its_four_fields_and_its_bibliography() -> None:
    result = _bundle(correct(PUBLISHED))
    assert isinstance(result, model.Gated), result
    assert isinstance(result.value, dict)
    bibliography = result.value.pop("bibliography")
    assert result.value == {"title": PUBLISHED["title"], "authors": ["Karl Kappa", "Lena Lambda", "Mia Mu"], "year": 2004} | {
        "citation_label": "Kappa, Lambda et al. (2004)"
    }
    assert (bibliography["version"], bibliography["names"], result.binding) == ("published", PUBLISHED["names"], checks.binding(texts(KAPPA)))
    pdf = {"artifact": "pdf", "ref": f"{KAPPA}.pdf"}
    assert [(bibliography[name]["page"], bibliography[name]["status"], bibliography[name]["source"]) for name in ("title", "byline", "year")] == [
        (1, "verified", pdf)
    ] * 3


def test_a_title_page_on_physical_page_two_keeps_its_page_in_the_locators() -> None:
    cover = text.PageTexts(SHA[KAPPA], ("Cover of the issue.", *PAGES[KAPPA][:2]), BINDING.extractor, "f" * 64)
    quotes = {name: _page_two(PUBLISHED[name]) for name in ("title_quote", "byline_quote", "year_quote")}
    result = _bundle(correct(PUBLISHED | quotes), given={**TEXTS, KAPPA: cover})
    assert isinstance(result, model.Gated), result
    assert isinstance(result.value, dict)
    assert [locator["page"] for name, locator in result.value["bibliography"].items() if name in {"title", "byline", "year"}] == [2, 2, 2]


def test_a_name_or_title_equal_to_the_identified_one_but_for_case_takes_its_casing() -> None:
    names = [{"family": "KAPPA", "given": "KARL"}, *PUBLISHED["names"][1:]]
    result = _bundle(correct(PUBLISHED, names=names, title="LATTICE MODELS OF GRANULAR FLOW"))
    assert isinstance(result, model.Gated), result
    assert isinstance(result.value, dict)
    assert (result.value["title"], result.value["authors"][0]) == ("Lattice models of granular flow", "Karl Kappa")


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        pytest.param(
            {"year_quote": TITLE_PAGE | {"quote": "resolve granular flow on a grid. Lattice models are reviewed"}},
            "quote_not_verified",
            id="cross-page",
        ),
        pytest.param({"title_quote": TITLE_PAGE | {"quote": "LATTICE MODELS OF GRANULAR FLOWS: A REVIEW"}}, "quote_not_verified", id="fuzzy"),
        pytest.param({"names": [PUBLISHED["names"][1], PUBLISHED["names"][0], PUBLISHED["names"][2]]}, "byline_not_attested", id="order"),
        pytest.param({"names": PUBLISHED["names"][:2]}, "byline_not_attested", id="missing-author"),
        pytest.param({"year": 2003}, "year_not_attested", id="year-elsewhere-on-the-page"),
        pytest.param({"title": "Lattice Models of Granular Flows"}, "title_not_attested", id="title"),
        pytest.param({"year_quote": None}, "invalid_bundle", id="published-without-year-quote"),
        pytest.param({"names": [{"family": "Kappa", "given": "Karl"}, {"family": "LAMBDA", "given": "Lena"}]}, "invalid_bundle", id="capitals"),
        pytest.param({"names": []}, "invalid_bundle", id="no-name"),
        pytest.param(
            {"names": [{"family": "Kappa1", "given": "Karl"}, {"family": "Lambda2", "given": "Lena"}, PUBLISHED["names"][2]]},
            "invalid_bundle",
            id="markers-in-families",
        ),
        pytest.param({"title": "<i></i>"}, "invalid_bundle", id="title-blank-once-cleaned"),
        pytest.param({"names": [{"family": "Kappa", "given": "&nbsp;"}, *PUBLISHED["names"][1:]]}, "invalid_bundle", id="name-blank-once-cleaned"),
        pytest.param({"year_quote": _page_two(PUBLISHED["year_quote"])}, "invalid_evidence_page", id="two-pages"),
        pytest.param({name: PUBLISHED[name] | {"page": 3} for name in QUOTES}, "invalid_evidence_page", id="page-3"),
        pytest.param({name: PUBLISHED[name] | {"page": 0} for name in QUOTES}, "invalid_evidence_page", id="page-0"),
        pytest.param({"byline_quote": PUBLISHED["byline_quote"] | {"page": -1}}, "invalid_evidence_page", id="negative-page"),
        pytest.param({"names": [{"family": "Kappa et al.", "given": "Karl"}]}, "invalid_citation_label", id="label"),
        pytest.param({"version": "other"}, "invalid_bundle", id="other-with-title-quote"),
    ],
)
def test_a_bundle_is_refused_with_its_named_reason(changes: dict[str, Any], reason: str) -> None:
    assert reason in _bundle_reasons(correct(PUBLISHED, **changes))


def test_a_reject_and_surplus_quotes_are_refused() -> None:
    reject = {"item": "metadata.bibliography", "action": "reject", "reason": "no publication year"}
    assert "insufficient_evidence: no publication year" in _bundle_reasons(reject)
    assert "invalid_bundle: surplus evidence" in _bundle_reasons(correct(PUBLISHED) | {"quotes": [PUBLISHED["byline_quote"]]})
    assert _bundle_reasons(reject | {"quotes": [PUBLISHED["byline_quote"]]}).startswith("invalid_bundle: surplus evidence")  # before the reject
    assert "invalid_bundle: action keep" in _bundle_reasons({"item": "metadata.bibliography", "action": "keep"})


def test_a_metadata_candidate_out_of_scope_and_a_bundle_the_schema_refuses_are_named() -> None:
    assert "item_out_of_scope" in _bundle_reasons(correct(PUBLISHED), GAMMA)  # excluded: no metadata item in its manifest
    found = manifest.build_manifest(PROJECT, KAPPA, texts(KAPPA), "metadata")
    other = gate.gate(
        PROJECT, found, model.Candidate.model_validate(correct(PUBLISHED)), {KAPPA: texts(KAPPA, SHA[ALPHA])}, layouts={}, run="r", group="g"
    )
    assert isinstance(other, model.Refused)
    assert "item_out_of_scope" in "; ".join(other.reasons)  # page texts of another PDF
    names = [*PUBLISHED["names"][:2], {"family": "Mu&lpar;Ma&rpar;", "given": "Mia"}]  # cleaned to a family with parentheses
    printed = _printed(KAPPA, BYLINE, "Karl Kappa1, Lena Lambda2 and Mia Mu(Ma)*")
    byline = TITLE_PAGE | {"quote": "Karl Kappa1, Lena Lambda2 and Mia Mu(Ma)*"}
    assert "invalid_record: schema" in _bundle_reasons(correct(PUBLISHED, names=names, byline_quote=byline), given=printed)


def test_another_version_keeps_the_identified_title_and_year_and_takes_the_printed_people() -> None:
    result = _bundle(correct(OTHER))
    assert isinstance(result, model.Gated), result
    assert isinstance(result.value, dict)
    assert (result.value["title"], result.value["year"], result.value["citation_label"]) == (
        "Lattice models of granular flow",
        2003,
        "Kappa, Lambda et al. (2003)",
    )
    assert (result.value["bibliography"]["title"], result.value["bibliography"]["year"]) == (None, None)
    undated = _with(KAPPA, year=None, citation_label="Kappa (n.d.)")
    result = _bundle(correct(OTHER, year=None), project=undated)
    assert isinstance(result, model.Gated), result
    assert isinstance(result.value, dict)
    assert (result.value["year"], result.value["citation_label"]) == (None, "Kappa, Lambda et al. (n.d.)")
    assert "other_changes_publication" in _bundle_reasons(correct(OTHER, title=PUBLISHED["title"]))
    assert "other_changes_publication" in _bundle_reasons(correct(OTHER, year=2004))


def test_another_version_keeps_identified_names_that_differ_from_the_byline_only_in_spelling() -> None:
    result = _bundle(correct(PREPRINT), MU)
    assert isinstance(result, model.Gated), result
    assert isinstance(result.value, dict)
    assert (result.value["authors"], result.value["citation_label"]) == (["Miriam Muller", "Maximilian Moser"], "Muller, Moser (2022)")
    printed = [{"family": "Müller", "given": "Miriam"}, PREPRINT["names"][1]]
    assert "other_changes_publication: the byline shows the identified people" in _bundle_reasons(correct(PREPRINT, names=printed), MU)


@pytest.mark.parametrize(
    ("identified", "printed"),
    [
        ("M. Muller", "Miriam Müller"),
        ("Miriam Muller", "M. Müller"),
        ("J.-P. Muller", "Jean-Pierre Müller"),
        ("J.P. Muller", "Jean-Pierre Müller"),
        ("M. Muller", "Miriam Mu\N{DIAERESIS}ller"),  # a LaTeX spacing accent
    ],
)
def test_another_version_keeps_identified_names_that_differ_from_the_byline_only_in_initials(identified: str, printed: str) -> None:
    project, given = _with(MU, authors=[identified, "Maximilian Moser"]), _printed(MU, "Miriam Müller", printed)
    byline = TITLE_PAGE | {"quote": f"{printed}1, Maximilian Moser2"}

    def bundle(display: str) -> dict[str, Any]:
        first, family = display.split()
        return correct(PREPRINT, names=[{"family": family, "given": first}, PREPRINT["names"][1]], byline_quote=byline)

    assert isinstance(_bundle(bundle(identified), MU, project, given), model.Gated)
    assert "other_changes_publication" in _bundle_reasons(bundle(printed), MU, project, given)


def _first_of_mu(identified: str, printed: str, named: str) -> tuple[dict[str, Any], str, store.Project, _Texts]:
    """Return the arguments of `_bundle` for MU's preprint whose first author is identified and printed otherwise, named `named`."""
    given, family = named.rsplit(" ", 1)  # `given family`
    project, pages = _with(MU, authors=[identified, "Maximilian Moser"]), _printed(MU, "Miriam Müller", printed)
    byline = TITLE_PAGE | {"quote": f"{printed}1, Maximilian Moser2"}
    return correct(PREPRINT, names=[{"family": family, "given": given}, PREPRINT["names"][1]], byline_quote=byline), MU, project, pages


BAREK = "M\N{RIGHT SINGLE QUOTATION MARK}Barek Müller"  # a single given word with an apostrophe inside, a name word


@pytest.mark.parametrize(
    ("identified", "printed", "named"),
    [
        pytest.param("Andrew M. Muller", "Andrew Müller", "Andrew Müller", id="middle-initial-absent"),
        pytest.param("Nathaniel Muller", "Nathaniel A. Müller", "Nathaniel A. Müller", id="middle-initial-added"),
        pytest.param("J. R. Muller", "John Müller", "John Müller", id="initials-for-a-word"),
        pytest.param("Michael Muller", "Mikhail Müller", "Mikhail Müller", id="same-initial-other-spelling"),
        pytest.param("Seung Jae Muller", "Seungjae Müller", "Seungjae Müller", id="given-words-joined"),
        pytest.param("Michael Muller", BAREK, BAREK, id="spelled-otherwise-with-an-apostrophe"),
        pytest.param("Andrew M. Muller", "Müller, Andrew", "Andrew Müller", id="family-given"),
        pytest.param("Nathaniel Muller", "Müller, Nathaniel A.", "Nathaniel A. Müller", id="family-given-middle-initial-added"),
        pytest.param("Michael Muller", "Müller, Mikhail", "Mikhail Müller", id="family-given-other-spelling"),
    ],
)
def test_another_version_keeps_identified_names_with_the_same_family_and_first_letter(identified: str, printed: str, named: str) -> None:
    assert isinstance(_bundle(*_first_of_mu(identified, printed, identified)), model.Gated)
    assert "other_changes_publication" in _bundle_reasons(*_first_of_mu(identified, printed, named))  # the same rule


@pytest.mark.parametrize(
    ("identified", "printed"),
    [
        pytest.param("Mia Muller", "Lena Müller", id="another-first-letter"),
        pytest.param("Andrew Muller", "Andrew Gordon Müller", id="whole-given-word-added"),
        pytest.param("Miriam Muller", "Miriam Mahler", id="another-family"),
        pytest.param("Max Muller", "Mia L. Müller", id="spelled-otherwise-with-an-initial"),
        pytest.param("Κατερίνα Σαμαρά", "Katerina Samara", id="another-script"),
        pytest.param("\N{ACUTE ACCENT} Muller", "Miriam Müller", id="given-part-folding-to-nothing"),
    ],
)
def test_another_version_takes_the_printed_names_of_another_person(identified: str, printed: str) -> None:
    assert "byline_not_attested" in _bundle_reasons(*_first_of_mu(identified, printed, identified))
    assert isinstance(_bundle(*_first_of_mu(identified, printed, printed)), model.Gated)


@pytest.mark.parametrize(
    ("printed", "reason"),
    [
        pytest.param("Karl Kappa, Mia A. Mu", None, id="kept"),
        pytest.param("Mia Mu, Karl Kappa", "byline_not_attested", id="order"),
        pytest.param("Karl Kappa Max Lambda Mia Mu", "byline_not_attested", id="left-out-person-spaced"),
        pytest.param("Karl Kappa, Max Lambda Mia Mu", "byline_not_attested", id="left-out-person-after-a-comma"),
        pytest.param("Karl Kappa, Max L. Mu", "byline_not_attested", id="left-out-person-cut"),
        pytest.param("Karl A. B. Kappa, Mia Mu", None, id="initials-added-before-a-comma"),
        pytest.param("Karl A. B. Kappa Mia Mu", "byline_not_attested", id="initials-added-before-whitespace-alone"),
        pytest.param("Karl Kappa Mia A. B. Mu", "byline_not_attested", id="initials-added-after-whitespace-alone"),
    ],
)
def test_another_version_keeping_the_identified_names_absorbs_no_left_out_person(printed: str, reason: str | None) -> None:
    names = [PUBLISHED["names"][0], PUBLISHED["names"][2]]
    bundle = correct(OTHER, names=names, byline_quote=TITLE_PAGE | {"quote": printed})
    _decided(_bundle(bundle, project=_with(KAPPA, authors=["Karl Kappa", "Mia Mu"]), given=_printed(KAPPA, BYLINE, printed)), reason)


@pytest.mark.parametrize(
    ("printed", "names", "reason"),
    [
        pytest.param(
            BYLINE,
            [{"family": "Karl", "given": None}, {"family": "Kappa", "given": None}, *PUBLISHED["names"][1:]],
            "byline_not_attested",
            id="split",
        ),
        pytest.param(BYLINE, [{"family": "Lambda", "given": "Karl Kappa1, Lena"}, PUBLISHED["names"][2]], "invalid_bundle", id="merged"),
        pytest.param("Karl Kappa1 Lena Lambda2 Mia Mu3", PUBLISHED["names"], None, id="space-after-markers"),
        pytest.param("Karl Kappa * 1 2 Lena Lambda 2 Mia Mu 3", PUBLISHED["names"], None, id="spaced-marker-run"),  # as ICML prints them
        pytest.param(
            "Karl Kappa1, Ana Sánchez-\nGonzález\nMia Mu*",
            [PUBLISHED["names"][0], {"family": "Sánchez-González", "given": "Ana"}, PUBLISHED["names"][2]],
            None,
            id="wrapped-family-and-line-break",
        ),
        pytest.param(
            "Karl Kappa1, Ana Sánchez-\nGonzález\nMia Mu*",
            [PUBLISHED["names"][0], {"family": "Sánchez-", "given": "Ana"}, {"family": "González", "given": None}, PUBLISHED["names"][2]],
            "byline_not_attested",
            id="wrap-no-separator",
        ),
    ],
)
def test_a_byline_separates_its_authors_only_at_separators(printed: str, names: list[dict[str, Any]], reason: str | None) -> None:
    byline = TITLE_PAGE | {"quote": " ".join(printed.split())}  # quoted on one line: the page's line breaks count
    _decided(_bundle(correct(PUBLISHED, names=names, byline_quote=byline), given=_printed(KAPPA, BYLINE, printed)), reason)


@pytest.mark.parametrize("wrapped", ["GRANU- lar", "GRANUlar"])  # the wrap quoted as a hyphen and a space, or joined
def test_a_title_wrapped_at_a_line_end_hyphen_is_attested_joined(wrapped: str) -> None:
    title = TITLE_PAGE | {"quote": f"LATTICE MODELS OF {wrapped} FLOW: A REVIEW"}
    _decided(_bundle(correct(PUBLISHED, title_quote=title), given=_printed(KAPPA, "GRANULAR FLOW", "GRANU-\nlar FLOW")), None)


@pytest.mark.parametrize(
    ("title", "reason"), [("Lattice Models of Granular Flow 2", "title_not_attested"), ("Lattice Models of Granular Flow 2.5: A Review", None)]
)
def test_a_title_cannot_end_inside_a_printed_number(title: str, reason: str | None) -> None:
    quote = TITLE_PAGE | {"quote": "LATTICE MODELS OF GRANULAR FLOW 2.5: A REVIEW"}
    _decided(_bundle(correct(PUBLISHED, title=title, title_quote=quote), given=_printed(KAPPA, "GRANULAR FLOW:", "GRANULAR FLOW 2.5:")), reason)


@pytest.mark.parametrize(
    ("phrase", "reason"),
    [
        ("Published online in issue .2004 of the journal", "year_not_attested"),
        ("Published online in issue -2004 of the journal", "year_not_attested"),
        ("Journal of Lattice Studies, volume 12 (2004)", None),
        ("Published online on 12 March 2004.", None),
        ("Copyright © 2004 Lattice Society, all rights reserved", None),
    ],
    ids=["decimal", "signed", "parenthesized", "sentence-end", "copyright"],
)
def test_a_year_is_attested_only_as_a_whole_unsigned_four_digit_number(phrase: str, reason: str | None) -> None:
    given = _printed(KAPPA, "Published online 12 March 2004, received 3 May 2003.", phrase)
    _decided(_bundle(correct(PUBLISHED, year_quote=TITLE_PAGE | {"quote": phrase}), given=given), reason)


@pytest.mark.parametrize(
    ("old", "new", "changes", "reason"),
    [
        pytest.param(
            "Published online 12 March 2004, received 3 May 2003.",
            "Published in issue .2004 of the journal of lattice studies",
            {"year_quote": TITLE_PAGE | {"quote": "2004 of the journal of lattice studies"}},
            "year_not_attested",
            id="year-after-a-point",
        ),
        pytest.param(  # the quote stands whole in one line and as the start of the issue number 2004.5
            "Published online 12 March 2004, received 3 May 2003.",
            "Published in issue 2004\nPublished in issue 2004.5 of the journal",
            {"year_quote": TITLE_PAGE | {"quote": "Published in issue 2004"}},
            "year_not_attested",
            id="year-before-a-point-and-digit",
        ),
        pytest.param(  # the quote stands whole in a running head and as the start of the title's FLOW 2.5
            "LATTICE MODELS OF GRANULAR FLOW:",
            "LATTICE MODELS OF GRANULAR FLOW 2\nLATTICE MODELS OF GRANULAR FLOW 2.5:",
            {"title": "Lattice Models of Granular Flow 2", "title_quote": TITLE_PAGE | {"quote": "LATTICE MODELS OF GRANULAR FLOW 2"}},
            "title_not_attested",
            id="title-before-a-point-and-digit",
        ),
        pytest.param("1-9\nLATTICE", "1-9.LATTICE", {}, "title_not_attested", id="title-after-a-digit-and-point"),
        pytest.param(  # the year starts its quote after a space, the title fills its quote between line breaks
            "Published online 12 March 2004, received 3 May 2003.",
            "Published in issue 2004 of the journal of lattice studies",
            {"year_quote": TITLE_PAGE | {"quote": "2004 of the journal of lattice studies"}},
            None,
            id="ordinary-edges",
        ),
    ],
)
def test_a_year_or_title_at_a_quote_edge_is_bounded_by_the_page_around_it(old: str, new: str, changes: dict[str, Any], reason: str | None) -> None:
    _decided(_bundle(correct(PUBLISHED, **changes), given=_printed(KAPPA, old, new)), reason)


# Title pages as cached from real PDFs (LaTeX spacing accents, CRLF line breaks, affiliation lines shortened, each letter
# mark at a line start or glued to a capital), printed right below KAPPA's title in place of its byline, which closes the
# page instead (the manifest's identity check needs its surname)
ACUTE, HAT = "\N{ACUTE ACCENT}", "\N{MODIFIER LETTER CIRCUMFLEX ACCENT}"
DOMINGUES = (
    f"Margarete O. Domingues a,b,*, So{HAT}nia M. Gomes c\r\n, Olivier Roussel d\r\n, Kai Schneider b,e\r\naLaborato{ACUTE}rio Associado, "
    "Brazil bLaboratoire de Simulation, France\r\nc Universidade Estadual de Campinas, Brazil\r\nd Institut Karlsruhe, Germany\r\ne Centre CMI"
)
TO_X = "".join(f"\r\n{letter}Institute" for letter in "fghijklmnopqrstuvwx")  # after DOMINGUES, the letters a to x printed as marks
MARKS = "\r\n".join(f"{letter} Institute" for letter in "abcdefg")  # the letters a to g printed as marks
SPLIT = "Ana Sánchez-, González\r\nAna Sánchez-\r\nDepartment of Mathematics\r\nGonzález"  # two names, then one wrapped across a line
DOMINGUES_QUOTE = f"Margarete O. Domingues a,b,*, So{HAT}nia M. Gomes c , Olivier Roussel d , Kai Schneider b,e"
DOMINGUES_NAMES = ["Margarete O. Domingues", "Sônia M. Gomes", "Olivier Roussel", "Kai Schneider"]
FADAI = (
    "Nabil T. Fadaia\r\n, John Melroseb,c\r\n, Colin P. Pleasea\r\n, Alexandra Schulmanb\r\na Mathematical Institute, University of Oxford\r\n"
    "b\r\nJacobs Douwe Egberts R&D UK Ltd\r\nc Koninklijke Douwe Egberts B.V."
)
FADAI_QUOTE = "Nabil T. Fadaia , John Melroseb,c , Colin P. Pleasea , Alexandra Schulmanb"
FADAI_NAMES = ["Nabil T. Fadai", "John Melrose", "Colin P. Please", "Alexandra Schulman"]
AFFILIATION = f"E\r\n{ACUTE} cole Polytechnique de Montre{ACUTE}al, Montre{ACUTE}al, Quebec, Canada H3C 3A7"
GRMELA = f"Miroslav Grmela\r\n{AFFILIATION}\r\nHans Christian O¨ ttinger\r\nETH Zu¨rich"
GRMELA_QUOTE = " ".join(GRMELA.removesuffix("\r\nETH Zu¨rich").split())
VERLET = 'Computer "Experiments"on Classical Fluids. I. Thermodynamical\nProperties of Lennard-Jones Molecules*'


def _names(*displays: str) -> list[dict[str, Any]]:
    """Return the names of the displays, the last word the family."""
    return [{"family": display.rsplit(" ", 1)[-1], "given": display.rsplit(" ", 1)[0] if " " in display else None} for display in displays]


def _below(printed: str) -> _Texts:
    """Return the page texts with a text printed on KAPPA's first page right below its title, its byline closing the page."""
    first = PAGES[KAPPA][0]
    return _printed(KAPPA, first, f"{first.replace(BYLINE, printed)}\n{BYLINE}")


def _titled(printed: str) -> _Texts:
    """Return the page texts with a title printed on KAPPA's first page right above its byline, below its own title."""
    return _printed(KAPPA, BYLINE, f"{printed}\n{BYLINE}")


def _byline(printed: str, quote: str, *displays: str, project: store.Project = PROJECT) -> model.Gated | model.Refused:
    """Return the result of KAPPA's bundle with a byline printed right below its title, its quote and the names of the displays."""
    bundle = correct(PUBLISHED, names=_names(*displays), byline_quote=TITLE_PAGE | {"quote": quote})
    return _bundle(bundle, project=project, given=_below(printed))


def _paged(*pages: str) -> _Texts:
    """Return the page texts with KAPPA's PDF printing these pages."""
    return {**TEXTS, KAPPA: text.PageTexts(SHA[KAPPA], pages, BINDING.extractor, "f" * 64)}


@pytest.mark.parametrize(
    ("printed", "quote", "displays", "reason"),
    [
        pytest.param("Hazime MORI", "Hazime MORI", ["Hazime Mori"], None, id="one-author"),
        pytest.param("Hazime MORI, Karl Kappa", "Hazime MORI", ["Hazime Mori", "Karl Kappa"], "byline_not_attested", id="one-of-two"),
        pytest.param("Hazime MORI, Karl Kappa", "Hazime MORI", ["Hazime Mori"], "byline_not_attested", id="one-of-two-quoted-and-named"),
    ],
)
def test_a_short_byline_quote_is_accepted_only_when_it_attests_all_the_names(
    printed: str, quote: str, displays: list[str], reason: str | None
) -> None:
    _decided(_byline(printed, quote, *displays), reason)


@pytest.mark.parametrize(
    ("old", "new", "quote", "reason"),
    [
        pytest.param("A REVIEW\nKarl Kappa1", "A REVIEW Karl Kappa1", BYLINE, None, id="on-the-title-line"),
        pytest.param("on a grid.", "on a grid.\n* Hazime MORI", "Hazime MORI", "byline_not_attested: the byline quote is no whole", id="footnote"),
        pytest.param(BYLINE, f"{BYLINE}\nby Hazime MORI", "Hazime MORI", "byline_not_attested", id="word-before"),
        pytest.param(BYLINE, f"{BYLINE}\nHazime MORI,\nKarl Kappa", "Hazime MORI", "byline_not_attested", id="separator-at-its-end"),
        pytest.param(BYLINE, f"{BYLINE}\nHazime MORI\n, Karl Kappa", "Hazime MORI", "byline_not_attested", id="separator-opening-the-next-line"),
        pytest.param(BYLINE, "Karl Kappa,\nHazime MORI", "Hazime MORI", "byline_not_attested", id="separator-before"),
    ],
)
def test_a_byline_quote_is_the_whole_author_run_right_below_the_title(old: str, new: str, quote: str, reason: str | None) -> None:
    names = PUBLISHED["names"] if quote == BYLINE else _names("Hazime Mori")
    bundle = correct(PUBLISHED, names=names, byline_quote=TITLE_PAGE | {"quote": quote})
    _decided(_bundle(bundle, given=_printed(KAPPA, old, new)), reason)


@pytest.mark.parametrize(
    ("printed", "reason"),
    [pytest.param(BYLINE, None, id="names-alone-on-its-last-line"), pytest.param(f"Hazime MORI, {BYLINE}", "byline_not_attested", id="name-before")],
)
def test_a_title_quote_reaching_into_the_byline_exempts_nothing_before_it(printed: str, reason: str | None) -> None:
    title = TITLE_PAGE | {"quote": f"{PUBLISHED['title_quote']['quote']} {printed}"}  # a short title quoted with the line below it
    _decided(_bundle(correct(PUBLISHED, title_quote=title), given=_printed(KAPPA, BYLINE, printed)), reason)


def test_a_title_quote_reaching_past_the_byline_anchors_the_title_block_at_the_title_itself() -> None:
    first = PAGES[KAPPA][0]
    title = TITLE_PAGE | {"quote": " ".join(first[first.index("LATTICE") :].split())}  # the title down to the abstract's end
    bundle = correct(PUBLISHED, names=_names("Hazime Mori"), title_quote=title, byline_quote=TITLE_PAGE | {"quote": "Hazime MORI"})
    _decided(_bundle(bundle, given=_printed(KAPPA, "on a grid.", "on a grid.\nHazime MORI")), "byline_not_attested: the byline quote is no whole")


@pytest.mark.parametrize(
    ("printed", "quote", "displays", "reason"),
    [
        pytest.param("Karl Kappa\nLena Lambda", "Karl Kappa", ["Karl Kappa"], "a name line continues the author run", id="coauthor-after"),
        pytest.param("Karl Kappa\nLena Lambda", "Lena Lambda", ["Lena Lambda"], "a name line continues the author run", id="first-author-above"),
        pytest.param("Hazime MORI\nAbstract", "Hazime MORI", ["Hazime Mori"], None, id="heading"),
        pytest.param("Hazime MORI\nResearch Institute for Fundamental Physics", "Hazime MORI", ["Hazime Mori"], None, id="affiliation-sign"),
        pytest.param("Hazime MORI\nA theory of many-particle systems is developed", "Hazime MORI", ["Hazime Mori"], None, id="lowercase-text"),
        pytest.param(  # as ICLR prints it: no person's name holds a hyphenated lowercase part
            "Rene Winchenbach & Nils Thuerey\nPhysics-based Simulation Group",
            "Rene Winchenbach & Nils Thuerey",
            ["Rene Winchenbach", "Nils Thuerey"],
            None,
            id="hyphenated-affiliation",
        ),
        pytest.param(  # each affiliation led by its mark
            "Miguel Liu-Schiaffini1, Anima Anandkumar3\n1Caltech 2CU Boulder 3NVIDIA",
            "Miguel Liu-Schiaffini1, Anima Anandkumar3",
            ["Miguel Liu-Schiaffini", "Anima Anandkumar"],
            None,
            id="leading-marks",
        ),
    ],
)
def test_a_name_line_after_the_byline_or_between_the_title_and_it_continues_the_author_run(
    printed: str, quote: str, displays: list[str], reason: str | None
) -> None:
    _decided(_byline(printed, quote, *displays), reason)


def test_a_short_title_quote_stays_too_short() -> None:
    bundle = correct(PUBLISHED, title="Granular Flow", title_quote=TITLE_PAGE | {"quote": "Granular Flow"})
    assert "quote_not_verified: the title quote, unverified: quote too short" in _bundle_reasons(bundle, given=_below("Granular Flow"))


@pytest.mark.parametrize(
    ("printed", "quote", "displays", "reason"),
    [
        pytest.param(DOMINGUES, DOMINGUES_QUOTE, DOMINGUES_NAMES, None, id="after-a-space"),
        pytest.param(FADAI, FADAI_QUOTE, FADAI_NAMES, None, id="glued-before-a-line-end-or-comma"),
        pytest.param(
            FADAI.replace("Fadaia\r\n,", "Fadaia*,"), FADAI_QUOTE.replace("Fadaia ,", "Fadaia*,"), FADAI_NAMES, None, id="glued-before-a-symbol"
        ),
        pytest.param(
            FADAI.replace("Fadaia\r\n,", "Fadaia *,"),
            FADAI_QUOTE.replace("Fadaia ,", "Fadaia *,"),
            FADAI_NAMES,
            None,
            id="glued-before-a-spaced-symbol",
        ),
        pytest.param(
            FADAI.replace("Fadaia", "FadaiA"), FADAI_QUOTE.replace("Fadaia", "FadaiA"), FADAI_NAMES, "byline_not_attested", id="glued-uppercase"
        ),
        pytest.param(  # "g" is no affiliation mark of the page: a name that is another's prefix stays refused
            "Wei Cheng, Hao Li\r\na Mathematical Institute\r\nb Physics Department",
            "Wei Cheng, Hao Li",
            ["Wei Chen", "Hao Li"],
            "byline_not_attested",
            id="glued-without-evidence",
        ),
        pytest.param(  # nor is a lone "g" without the marks a to f before it
            "Wei Cheng, Hao Li\r\ng Graduate Institute",
            "Wei Cheng, Hao Li",
            ["Wei Chen", "Hao Li"],
            "byline_not_attested",
            id="glued-without-its-run",
        ),
        pytest.param(  # the page prints the marks a to g, but no plain "g" after Chen
            f"Wei Chen\N{LATIN SMALL LETTER G WITH ACUTE}, Hao Li\r\n{MARKS}",
            "Wei Chen\N{LATIN SMALL LETTER G WITH ACUTE}, Hao Li",
            ["Wei Chen", "Hao Li"],
            "byline_not_attested",
            id="glued-accented",
        ),
        pytest.param(  # the page prints the marks a to g, but a marker symbol added for real bylines licenses no glued letter
            f"Wei Cheng★, Hao Li\r\n{MARKS}", "Wei Cheng★, Hao Li", ["Wei Chen", "Hao Li"], "byline_not_attested", id="glued-before-a-new-symbol"
        ),
        pytest.param(  # nor does the middle dot, a separator added for real bylines
            f"Wei Cheng· Hao Li\r\n{MARKS}", "Wei Cheng· Hao Li", ["Wei Chen", "Hao Li"], "byline_not_attested", id="glued-before-a-middle-dot"
        ),
        pytest.param(  # "x" is a mark of the page, but a glued one must come before a separator or marker
            DOMINGUES.replace("Domingues", "Dominguesx") + TO_X,
            DOMINGUES_QUOTE.replace("Domingues", "Dominguesx"),
            DOMINGUES_NAMES,
            "byline_not_attested",
            id="glued-before-a-space-and-a-marker",
        ),
        pytest.param(
            DOMINGUES.replace("Domingues a,b,*,", "Dominguesa"),
            DOMINGUES_QUOTE.replace("Domingues a,b,*,", "Dominguesa"),
            DOMINGUES_NAMES,
            "byline_not_attested",
            id="glued-before-a-space-and-a-word",
        ),
        pytest.param(
            DOMINGUES.replace("Gomes c", "Gomesab"),
            DOMINGUES_QUOTE.replace("Gomes c", "Gomesab"),
            DOMINGUES_NAMES,
            "byline_not_attested",
            id="two-letters",
        ),
    ],
)
def test_a_lowercase_letter_the_page_prints_as_a_mark_is_a_marker_after_a_space_or_glued_before_a_separator(
    printed: str, quote: str, displays: list[str], reason: str | None
) -> None:
    _decided(_byline(printed, quote, *displays), reason)


@pytest.mark.parametrize(
    ("printed", "quote", "displays", "reason"),
    [
        pytest.param(GRMELA, GRMELA_QUOTE, ["Miroslav Grmela", "Hans Christian Öttinger"], None, id="between-names"),
        pytest.param(
            GRMELA,
            GRMELA_QUOTE.removeprefix("Miroslav Grmela "),
            ["Hans Christian Öttinger"],
            "byline_not_attested",
            id="starts-with-an-affiliation",
        ),
        pytest.param(GRMELA, GRMELA_QUOTE, ["Hans Christian Öttinger", "Miroslav Grmela"], "byline_not_attested", id="order-across-an-affiliation"),
        pytest.param(
            "Jane Doe\r\nJohn Roe\r\nMary Poe",
            "Jane Doe John Roe Mary Poe",
            ["Jane Doe", "Mary Poe"],
            "byline_not_attested",
            id="no-affiliation-sign",
        ),
        pytest.param(
            "Jane Doe1\r\nAbstract\r\nMary Poe2", "Jane Doe1 Abstract Mary Poe2", ["Jane Doe", "Mary Poe"], "byline_not_attested", id="heading"
        ),
        pytest.param(  # a marker digit is no affiliation sign: the left-out coauthor's line refuses
            "Jane Doe1\r\nJohn Roe2\r\nMary Poe3", "Jane Doe1 John Roe2 Mary Poe3", ["Jane Doe", "Mary Poe"], "byline_not_attested", id="digit-marker"
        ),
        pytest.param(
            "Jane Doe1\r\n75005 Paris, France\r\nMary Poe2",
            "Jane Doe1 75005 Paris, France Mary Poe2",
            ["Jane Doe", "Mary Poe"],
            None,
            id="postal-code",
        ),
        pytest.param(
            SPLIT,
            " ".join(SPLIT.split()),
            ["Ana Sánchez-", "González", "Ana Sánchez-González"],
            "byline_not_attested",
            id="wrap-across-a-dropped-line",
        ),
    ],
)
def test_affiliation_lines_between_the_names_of_a_byline_are_dropped_only_with_an_affiliation_sign(
    printed: str, quote: str, displays: list[str], reason: str | None
) -> None:
    _decided(_byline(printed, quote, *displays), reason)


DEFFERRARD = "Michaël Defferrard Xavier Bresson Pierre Vandergheynst"  # as NeurIPS prints it: whitespace alone between persons
RAHMAN = "Md Ashiqur Rahman rahman79@purdue.edu\r\nDepartment of Computer Science\r\nZachary E. Ross zross@caltech.edu"
IEEE = "Rui Fan, Member, IEEE, Hengli Wang, Graduate Student Member, IEEE,\r\nand Ming Liu (Senior Member, IEEE)"


@pytest.mark.parametrize(
    ("printed", "displays", "reason"),
    [
        pytest.param("A. Rieger and P. Wriggers\N{ASTERISK OPERATOR},†", ["A. Rieger", "P. Wriggers"], None, id="asterisk-operator"),
        pytest.param(
            "Angelo Fabbri a\r\n, Chiara Cevoli a,⇑\r\n, Laura Alessandrini b",
            ["Angelo Fabbri", "Chiara Cevoli", "Laura Alessandrini"],
            None,
            id="arrow",
        ),
        pytest.param(
            "Karl Kappa\N{ASTERISK OPERATOR} Lena Lambda⇑ Mia Mu",
            ["Karl Kappa", "Mia Mu"],
            "byline_not_attested",
            id="marker-before-a-left-out-person",
        ),
        pytest.param("Karl Kappa * 1 2 Lena Lambda 2 Mia Mu 3", ["Karl Kappa", "Mia Mu"], "byline_not_attested", id="spaced-run-left-out"),
        pytest.param(DOMINGUES.partition("\r\naLabor")[0], DOMINGUES_NAMES, None, id="spaced-letter-without-evidence"),
        pytest.param("Mohammad Mohseni n\r\n, Bernhard Peters", ["Mohammad Mohseni", "Bernhard Peters"], None, id="elsevier-corresponding-mark"),
        pytest.param(
            "Nabil T. Fadaia\r\n, John Melrose", ["Nabil T. Fadai", "John Melrose"], "byline_not_attested", id="glued-letter-without-evidence"
        ),
        pytest.param("Tom Shire1 · Kevin J. Hanley2 · Kevin Stratford3", ["Tom Shire", "Kevin J. Hanley", "Kevin Stratford"], None, id="middle-dot"),
        pytest.param("Marcel·lí Massó, Karl Kappa", ["Marcel·lí Massó", "Karl Kappa"], None, id="middle-dot-inside-a-name"),
        pytest.param("Marcel·lí Massó", ["Marcel", "lí Massó"], "byline_not_attested", id="middle-dot-between-letters"),  # no separator
        pytest.param(RAHMAN, ["Md Ashiqur Rahman", "Zachary E. Ross"], None, id="e-mail"),
        pytest.param("Karl Kappa a@x.org, Mia Mu", ["Karl Kappa", "Mia Mu"], None, id="e-mail-starting-like-a-letter-mark"),
        pytest.param("Karl Kappa 123@x.org, Mia Mu", ["Karl Kappa", "Mia Mu"], None, id="e-mail-starting-like-a-digit-mark"),
        pytest.param(IEEE, ["Rui Fan", "Hengli Wang", "Ming Liu"], None, id="ieee-grades"),
        pytest.param(  # the left-out person's line holds an e-mail, which is no affiliation sign
            "Karl Kappa kappa@lattice.org\r\nLena Lambda lambda@lattice.org\r\nMia Mu",
            ["Karl Kappa", "Mia Mu"],
            "byline_not_attested",
            id="e-mail-of-a-left-out-person",
        ),
        pytest.param("Karl Kappa\r\nShanghai, China\r\nMia Mu", ["Karl Kappa", "Mia Mu"], None, id="place-line"),
        pytest.param("Karl Kappa\r\nHangzhou, Zhejiang, China\r\nMia Mu", ["Karl Kappa", "Mia Mu"], None, id="place-line-of-single-words"),
        pytest.param(
            "Karl Kappa\r\nLena Lambda, Shanghai, China\r\nMia Mu",
            ["Karl Kappa", "Mia Mu"],
            "byline_not_attested",
            id="left-out-person-before-a-place",
        ),
        pytest.param("Karl Kappa\r\nJordan Lee\r\nMia Mu", ["Karl Kappa", "Mia Mu"], "byline_not_attested", id="country-name-of-a-left-out-person"),
        pytest.param("Karl Kappa\r\nEagle House, Oxford OX26ED, United Kingdom\r\nMia Mu", ["Karl Kappa", "Mia Mu"], None, id="postcode-word"),
        pytest.param("Karl Kappa\r\nLondon, SW7 2AZ, UK\r\nMia Mu", ["Karl Kappa", "Mia Mu"], None, id="postcode-words-in-a-place-line"),
        pytest.param(
            "Karl Kappa\r\nLena Lambda2\r\nMia Mu", ["Karl Kappa", "Mia Mu"], "byline_not_attested", id="marker-digit-glued-to-a-left-out-person"
        ),
        pytest.param(
            "Karl Kappa\r\nLena Lambda 12\r\nMia Mu", ["Karl Kappa", "Mia Mu"], "byline_not_attested", id="marker-digits-apart-from-a-left-out-person"
        ),
        pytest.param("Karl Kappa\r\nWei LI2\r\nMia Mu", ["Karl Kappa", "Mia Mu"], "byline_not_attested", id="capitals-family-with-a-marker-left-out"),
    ],
)
def test_the_print_forms_of_real_title_pages_attest_while_each_keeps_its_guard(printed: str, displays: list[str], reason: str | None) -> None:
    _decided(_byline(printed, " ".join(printed.split()), *displays), reason)


DEFFERRARD_NAMES = ["Michaël Defferrard", "Xavier Bresson", "Pierre Vandergheynst"]


@pytest.mark.parametrize(
    ("printed", "displays", "identified", "reason"),
    [
        pytest.param(DEFFERRARD, DEFFERRARD_NAMES, DEFFERRARD_NAMES, None, id="the-records-display-names"),
        pytest.param(  # as Wiley prints it: the record's family names, but a given name printed otherwise, so no display is the record's
            "Linjun Lu Fei Dai John P. Zaniewski",
            ["Linjun Lu", "Fei Dai", "John P. Zaniewski"],
            ["Linjun Lu", "Fei Dai", "John P Zaniewski"],
            "byline_not_attested",
            id="the-records-family-names-alone",
        ),
        pytest.param(DEFFERRARD, DEFFERRARD_NAMES[::2], DEFFERRARD_NAMES[::2], "byline_not_attested", id="a-person-left-out"),
        pytest.param(  # the record's family names end Karl Kappa and Mia Mu, but only its whole names show where Mia Mu starts
            "Karl Kappa Lena Lambda Mia Mu",
            ["Karl Kappa", "Lena Lambda Mia Mu"],
            ["Karl Kappa", "Mia Mu"],
            "byline_not_attested",
            id="a-person-left-out-as-given-names",
        ),
        pytest.param(  # the record names Karl Kappa alone: nothing shows where Ana Maria Kappa ends
            "Ana Maria Kappa Lena Lambda", ["Ana Maria", "Kappa Lena Lambda"], ["Karl Kappa"], "byline_not_attested", id="other-persons"
        ),
        pytest.param(  # the record's words split otherwise: its persons are Ana Maria Kappa and Lena Lambda
            "Ana Maria Kappa Lena Lambda",
            ["Ana Maria", "Kappa Lena Lambda"],
            ["Ana Maria Kappa", "Lena Lambda"],
            "byline_not_attested",
            id="the-records-names-split-otherwise",
        ),
    ],
)
def test_whitespace_alone_separates_two_persons_only_when_their_display_names_are_the_records_author_list(
    printed: str, displays: list[str], identified: list[str], reason: str | None
) -> None:
    _decided(_byline(printed, printed, *displays, project=_with(KAPPA, authors=identified)), reason)


@pytest.mark.parametrize(
    ("printed", "displays", "reason"),
    [
        pytest.param(  # the particle e before a name word is no mark, also where the record lists these persons
            "João Costa e Silva Maria Reis", ["João Costa", "Silva Maria Reis"], "byline_not_attested", id="particle-before-a-name-word"
        ),
        pytest.param(
            "Benjamin J. Glasser b , Alberto Cuitino c,n", ["Benjamin J. Glasser", "Alberto Cuitino"], None, id="before-a-separator-or-the-end"
        ),
    ],
)
def test_a_lowercase_letter_apart_from_a_name_is_a_mark_only_before_what_follows_a_mark(
    printed: str, displays: list[str], reason: str | None
) -> None:
    _decided(_byline(printed, printed, *displays, project=_with(KAPPA, authors=displays)), reason)


@pytest.mark.parametrize(
    ("lead", "quote", "reason"),
    [
        pytest.param("By ", "Stanley Osher* and Richard Sanders**", None, id="by-before-the-quote"),
        pytest.param("BY ", "BY Stanley Osher* and Richard Sanders**", None, id="by-in-the-quote"),
        pytest.param("Edited by ", "Stanley Osher* and Richard Sanders**", "byline_not_attested", id="another-word"),
    ],
)
def test_a_leading_by_alone_before_the_first_name_is_no_letter_before_the_byline(lead: str, quote: str, reason: str | None) -> None:
    _decided(_byline(f"{lead}Stanley Osher* and Richard Sanders**", quote, "Stanley Osher", "Richard Sanders"), reason)


@pytest.mark.parametrize("quote", ["Lena Lambda", "By Lena Lambda"])
def test_a_leading_by_is_admitted_only_below_a_title_span_never_in_another_versions_prose(quote: str) -> None:
    prose = "By Lena Lambda\nwe mean the person who combined the data."  # page 2, while page 1 holds the title block
    bundle = correct(OTHER, names=_names("Lena Lambda"), byline_quote={"page": 2, "place": "Section 1", "quote": quote})
    _decided(_bundle(bundle, given=_paged(PAGES[KAPPA][0], prose, *PAGES[KAPPA][2:])), "byline_not_attested")


@pytest.mark.parametrize(
    ("printed", "reason"),
    [
        pytest.param("Hazime MORI hmori@lattice.org", None, id="e-mail-on-its-line"),
        pytest.param("Hazime MORI\r\n, Senior Member, IEEE", None, id="grade-opening-the-next-line"),
        pytest.param("Hazime MORI\r\n, Senior Member, IEEE, Karl Kappa", "byline_not_attested", id="a-person-after-the-grade"),
        pytest.param("Hazime MORI\r\n, Senior Member, IEEE\r\nKarl Kappa", "byline_not_attested", id="a-person-after-a-grade-line"),
        pytest.param(  # as IEEE prints a separator alone on a line between two persons
            "Hazime MORI\r\n, Senior Member, IEEE\r\n,\r\nKarl Kappa, Fellow, IEEE", "byline_not_attested", id="a-person-after-a-separator-line"
        ),
        pytest.param("Hazime MORI\r\nand\r\nKarl Kappa", "byline_not_attested", id="a-person-after-an-and-line"),
        pytest.param("Hazime MORI\r\n,", None, id="a-separator-line-before-an-affiliation"),  # the affiliation line follows it
    ],
)
def test_an_annotation_after_the_byline_quote_stands_outside_it_like_a_marker(printed: str, reason: str | None) -> None:
    _decided(_byline(printed, "Hazime MORI", "Hazime Mori"), reason)


U_NO = f"{RAHMAN}\r\nSeismological Laboratory\r\nKamyar Azizzadenesheli kamyara@nvidia.com"  # as TMLR prints it, affiliations shortened
U_NO_NAMES = ["Md Ashiqur Rahman", "Zachary E. Ross", "Kamyar Azizzadenesheli"]


@pytest.mark.parametrize(
    ("printed", "quote", "displays", "reason"),
    [
        pytest.param(U_NO, "Md Ashiqur Rahman", U_NO_NAMES[:1], "a name line continues the author run", id="cut-after-the-first-person"),
        pytest.param(U_NO, " ".join(RAHMAN.split()), U_NO_NAMES[:2], "a name line continues the author run", id="cut-before-the-last-person"),
        pytest.param(U_NO, " ".join(U_NO.split()), U_NO_NAMES, None, id="complete"),
        pytest.param(  # an Elsevier heading ends the skip, so a title-cased line below it is never read as a name line
            f"{U_NO}\r\nNVIDIA Research\r\nARTICLE INFO\r\nStronger Performance Wider Field",
            " ".join(U_NO.split()),
            U_NO_NAMES,
            None,
            id="a-heading-below-the-affiliations",
        ),
        pytest.param(  # right after the byline, an affiliation line opening with a separator before a letter still refuses
            "Hazime MORI\r\n, Karl Kappa, Lattice University", "Hazime MORI", ["Hazime Mori"], "byline_not_attested", id="separator-opening-it"
        ),
    ],
)
def test_affiliation_lines_after_the_byline_are_skipped_to_the_line_below_them(
    printed: str, quote: str, displays: list[str], reason: str | None
) -> None:
    _decided(_byline(printed, quote, *displays), reason)


def test_every_occurrence_of_a_byline_quote_attests_also_one_overlapping_another() -> None:
    _decided(_byline("Li Li\nLi", "Li Li", "Li Li"), "byline_not_attested")  # its second occurrence, Li\nLi, is two lines


@pytest.mark.parametrize(("display", "reason"), [("Emre Sar\N{LATIN SMALL LETTER DOTLESS I}", None), ("Emre Sari", "byline_not_attested")])
def test_names_are_compared_case_aside_but_a_dotless_i_never_as_an_i(display: str, reason: str | None) -> None:
    printed = "Emre Sar\N{LATIN SMALL LETTER DOTLESS I}, Jane Doe"
    _decided(_byline(printed, printed, display, "Jane Doe"), reason)


@pytest.mark.parametrize(("display", "reason"), [("Hans Christian Öttinger", None), ("Hans Christian Üttinger", "byline_not_attested")])
def test_a_spacing_accent_folds_onto_its_own_letter_in_a_name(display: str, reason: str | None) -> None:
    printed = "Karl Kappa1, Hans Christian O\N{DIAERESIS} ttinger2"
    _decided(_byline(printed, printed, "Karl Kappa", display), reason)


@pytest.mark.parametrize(
    ("printed", "title", "reason"),
    [
        pytest.param(
            VERLET,
            'Computer "Experiments" on Classical Fluids. I. Thermodynamical Properties of Lennard-Jones Molecules',
            None,
            id="beside-punctuation-and-at-a-line-break",
        ),
        pytest.param(
            VERLET,
            'Computer "Experiments" on Clasical Fluids. I. Thermodynamical Properties of Lennard-Jones Molecules',
            "title_not_attested",
            id="one-letter",
        ),
        pytest.param("LATTICE MODELS OF GRANU\nLAR FLOW: A REVIEW", PUBLISHED["title"], None, id="line-break-inside-a-word"),
        pytest.param(
            "NOW HERE IN THE PHASE DIAGRAM OF GRANULAR FLOW", "Nowhere in the Phase Diagram of Granular Flow", "title_not_attested", id="space"
        ),
        pytest.param(
            "NOWHERE IN THE PHASE DIAGRAM OF GRANULAR FLOW", "Now Here in the Phase Diagram of Granular Flow", "title_not_attested", id="no-space"
        ),
        pytest.param(f"LATTICE MODELS OF GRANULAR FLOW IN MONTRE{ACUTE}AL", "Lattice Models of Granular Flow in Montréal", None, id="spacing-accent"),
        pytest.param(
            "BOUNDS FOR x² IN FINITE SAMPLES OF GRANULAR FLOW", "Bounds for x₂ in Finite Samples of Granular Flow", "title_not_attested", id="x2"
        ),
        pytest.param(VERLET, "\N{DIAERESIS}", "invalid_bundle", id="empty-once-folded"),
    ],
)
def test_a_title_differs_from_the_page_only_in_accents_and_in_whitespace_beside_punctuation_or_at_a_line_break(
    printed: str, title: str, reason: str | None
) -> None:
    quote = TITLE_PAGE | {"quote": " ".join(printed.split())}
    identified = _with(KAPPA, title=quote["quote"])  # the printed work's title as identified, so the span rule decides
    _decided(_bundle(correct(PUBLISHED, title=title, title_quote=quote), project=identified, given=_titled(printed)), reason)


DIFFERENT = "A different published title"  # a reference's title, not KAPPA's identified one
ABSTRACT = "Abstract. Lattice models resolve granular flow on a grid."  # the last line of KAPPA's title page


def _claimed(title: str, *displays: str) -> dict[str, Any]:
    """Return KAPPA's bundle claiming a title and the names of the displays, each quoted as printed on one line, the year quote its own."""
    quotes = {"title_quote": TITLE_PAGE | {"quote": title}, "byline_quote": TITLE_PAGE | {"quote": " and ".join(displays)}}
    return correct(PUBLISHED, title=title, names=_names(*displays), **quotes)


def test_a_reference_below_the_title_block_is_not_the_works_bibliography() -> None:
    given = _printed(KAPPA, BYLINE, f"{BYLINE}\nReferences\n{DIFFERENT}\nBob Writer")  # the year quote stands further down
    reasons = _bundle_reasons(_claimed(DIFFERENT, "Bob Writer"), given=given)
    assert "title_not_attested: the title is not this work's identified title" in reasons
    assert "byline_not_attested: a section heading precedes the title block" in reasons


@pytest.mark.parametrize(
    ("identified", "title", "reason"),
    [
        pytest.param(None, DIFFERENT, "title_not_attested: the title is not this work's identified title", id="another-title"),
        pytest.param(None, "Lattice Models of Granular Flow: A Survey", None, id="subtitle-added"),
        pytest.param("Lattice models of “granular” flow in Montréal", 'Lattice Models of "Granular" Flow in Montreal', None, id="typography"),
    ],
)
def test_a_published_title_is_this_works_identified_title(identified: str | None, title: str, reason: str | None) -> None:
    project = PROJECT if identified is None else _with(KAPPA, title=identified)
    given = _printed(KAPPA, "Journal", f"{title}\nKarl Kappa\nJournal")  # right above its byline at the top of the page
    _decided(_bundle(_claimed(title, "Karl Kappa"), project=project, given=given), reason)


@pytest.mark.parametrize("heading", ["References", "7. BIBLIOGRAPHY"])
def test_a_title_block_after_a_reference_heading_is_refused_also_with_the_identified_title(heading: str) -> None:
    title = "Lattice Models of Granular Flow, Part II"  # a self-citation, similar to KAPPA's identified title
    given = _printed(KAPPA, ABSTRACT, f"{heading}\n{title}\nKarl Kappa and Bob Writer")
    result = _bundle(_claimed(title, "Karl Kappa", "Bob Writer"), given=given)
    assert isinstance(result, model.Refused), result
    assert set(result.reasons) == {f"{name}_not_attested: a section heading precedes the title block" for name in ("title", "byline")}


@pytest.mark.parametrize(
    ("old", "new"),
    [
        pytest.param(  # as a journal printing its abstract column first
            "Journal", "Abstract\nLattice models resolve granular flow.\nKeywords: lattice models, granular flow\nJournal", id="abstract-first"
        ),
        pytest.param(ABSTRACT, f"{ABSTRACT}\n1. Introduction\nCite as: LATTICE MODELS OF GRANULAR FLOW: A REVIEW, 2004", id="title-in-the-foot"),
    ],
)
def test_other_headings_before_the_title_block_and_the_title_again_after_one_still_attest(old: str, new: str) -> None:
    _decided(_bundle(correct(PUBLISHED), given=_printed(KAPPA, old, new)), None)


HEAD = "LATTICE MODELS OF GRANULAR FLOW: A REVIEW\nLena Lambda • Mia Mu\nPublished online 12 March 2004\nLattice models are reviewed here."
CITED = "To cite this article: Karl Kappa, Lena Lambda and Mia Mu (2004) LATTICE MODELS OF GRANULAR FLOW: A REVIEW, Lattice Studies\n"
LINKED = "To link to this article: https://doi.org/10.1000/x\nPublished online 12 March 2004"


@pytest.mark.parametrize(
    ("pages", "reason"),
    [
        pytest.param(  # a running head on page 2 below KAPPA's title page, which prints the title and all three persons
            (PAGES[KAPPA][0], HEAD), "title_not_attested: page 1 before it prints the title", id="after-a-page-printing-the-title"
        ),
        pytest.param((HEAD, PAGES[KAPPA][0]), None, id="on-the-first-page-printing-the-title"),
        pytest.param((f"Lattice Studies\n{CITED}{LINKED}", HEAD), None, id="after-a-cover-printing-it-only-in-a-citation-box"),
        pytest.param(  # title parts on either side of a citation box, a blank line closing it, join into no title
            (f"LATTICE MODELS OF\n{CITED}\nGRANULAR FLOW: A REVIEW", HEAD), None, id="after-a-cover-parting-the-title-at-a-citation-box"
        ),
    ],
)
def test_a_published_title_block_stands_on_the_first_page_that_prints_the_title(pages: tuple[str, str], reason: str | None) -> None:
    printed = {
        "title_quote": "LATTICE MODELS OF GRANULAR FLOW: A REVIEW",
        "byline_quote": "Lena Lambda • Mia Mu",
        "year_quote": "Published online 12 March 2004",
    }
    quotes = {name: {"page": pages.index(HEAD) + 1, "place": "Head", "quote": quote} for name, quote in printed.items()}
    _decided(_bundle(correct(PUBLISHED, names=_names("Lena Lambda", "Mia Mu"), **quotes), given=_paged(*pages)), reason)


def test_a_long_byline_that_matches_none_of_its_name_orders_is_refused_fast() -> None:
    printed = "Li, " * 40 + "Xu"  # each Li the person Li or the start of Li, Li: no backtracking over the ways to read them
    started = time.perf_counter()
    result = _byline(printed, printed, "Li", "Li Li")
    assert time.perf_counter() - started < 2  # generous on purpose; exponential backtracking would run for hours
    _decided(result, "byline_not_attested")


def test_long_tokens_of_an_affiliation_line_are_searched_for_e_mail_addresses_fast() -> None:
    printed = f"Karl Kappa\r\nLattice Institute {'x' * 30000} {'y' * 30000}\r\nMia Mu"  # no address in them, at no start
    started = time.perf_counter()
    result = _byline(printed, " ".join(printed.split()), "Karl Kappa", "Mia Mu")
    assert time.perf_counter() - started < 2  # generous on purpose; trying an address at every letter takes several seconds
    _decided(result, None)


def test_a_long_run_of_brackets_is_searched_for_orcid_like_spans_fast() -> None:
    printed = f"Karl Kappa\nLattice Institute {'(' * 60000}\nMia Mu"  # no digit groups after the run
    started = time.perf_counter()
    result = _byline(printed, printed, "Karl Kappa", "Mia Mu")
    assert time.perf_counter() - started < 2  # generous on purpose; taking the run from each of its brackets takes seconds
    _decided(result, None)


THREE = ("Karl Kappa", "Lena Lambda", "Mia Mu")
ARABIC = "".join(chr(0x0660 + int(digit)) if digit.isdigit() else digit for digit in "0000-0002-1825-009")  # Arabic-Indic digits


@pytest.mark.parametrize(
    ("printed", "quote", "displays", "reason"),
    [
        pytest.param("Karl Kappa | Lena Lambda | Mia Mu", None, THREE, None, id="spaced-bar"),
        pytest.param("Karl Kappa¹ | Lena Lambda² | Mia Mu", None, THREE, None, id="spaced-bar-after-a-marker"),
        pytest.param("Karl Kappa|Lena Lambda|Mia Mu", None, THREE, "byline_not_attested", id="bar-without-spaces"),
        pytest.param("Karl Kappa |", "Karl Kappa", ["Karl Kappa"], "byline_not_attested", id="bar-at-the-end-edge"),
        pytest.param("Karl Kappa|", None, ["Karl Kappa|"], "invalid_bundle: a name part", id="bar-in-a-name"),
        pytest.param("Karl Kappa, M.S., Ph.D., Lena Lambda, PhD and Mia Mu, MD", None, THREE, None, id="degrees"),
        pytest.param("Karl Kappa, M.Eng., Lena Lambda and Mia Mu", None, THREE, "byline_not_attested", id="degree-off-the-list"),
        pytest.param("Karl Kappa,\nM.S.\nMia Mu", None, ["Karl Kappa", "Mia Mu"], "byline_not_attested", id="degree-on-a-line-of-its-own"),
        pytest.param("Karl Kappa [0000-0002-1825-0097], Lena Lambda (0000-0002-1694-233X) and Mia Mu", None, THREE, None, id="orcid"),
        pytest.param("Karl Kappa [0000-0002-1825-0098], Lena Lambda and Mia Mu", None, THREE, "byline_not_attested", id="orcid-bad-checksum"),
        pytest.param(f"Karl Kappa [{ARABIC}7]", None, ["Karl Kappa"], "byline_not_attested", id="orcid-in-other-digits"),
        pytest.param(  # an annotation after the quote stands outside it
            "Karl Kappa, Lena Lambda and Mia Mu (0000-0002-1825-0098)",
            "Karl Kappa, Lena Lambda and Mia Mu",
            THREE,
            "byline_not_attested",
            id="bad-orcid-after",
        ),
        pytest.param("Karl Kappa (0000-0002-1825-0097]", "Karl Kappa", ["Karl Kappa"], "byline_not_attested", id="unmatched-brackets-after"),
        pytest.param("Karl Kappa (0000-0002-1825-00977)", "Karl Kappa", ["Karl Kappa"], "byline_not_attested", id="orcid-digit-too-many-after"),
        pytest.param("Karl Kappa ((0000-0002-1825-0097)", "Karl Kappa", ["Karl Kappa"], "byline_not_attested", id="doubled-bracket-after"),
        pytest.param("Karl Kappa,\n(0000-0002-1825-0097)\nMia Mu", None, ["Karl Kappa", "Mia Mu"], None, id="orcid-line-inside"),
        pytest.param(  # on a line of the quote that holds no person, dropped as an affiliation line but for the bracket
            "Karl Kappa,\n(0000-0002-1825-0097))\nMia Mu", None, ["Karl Kappa", "Mia Mu"], "byline_not_attested", id="doubled-bracket-inside"
        ),
    ],
)
def test_the_closed_forms_of_bars_degrees_and_orcids_attest_and_their_near_misses_refuse(
    printed: str, quote: str | None, displays: Sequence[str], reason: str | None
) -> None:
    _decided(_byline(printed, quote or printed, *displays), reason)


TRUSKETT = ("Michael P. Howard", "Thomas M. Truskett")
STAR = "\N{ASTERISK OPERATOR}"
WINOVICH = f"Nick Winovich†a\r\n, Mitchell Daneker†b,c, Guang Lin{STAR}e,f,g"  # as the page prints it, its affiliations a to g below
GUO = ("Sicen Guo", "Qijun Chen", "Rui Fan")
CHOI = ("Jun Choi", "Ravi Kumar")


@pytest.mark.parametrize(
    ("printed", "displays", "reason"),
    [
        pytest.param("Michael P. Howard, Thomas M.\r\nTruskett", TRUSKETT, None, id="name-wrap-before-the-family"),
        pytest.param("Michael P. Howard, Thomas\r\nM. Truskett", TRUSKETT, None, id="name-wrap-between-given-words"),
        pytest.param("DOMENICO\r\nBONANNI2 AND GIANLUIGI ROZZA1", ["Domenico Bonanni", "Gianluigi Rozza"], None, id="name-wrap-in-capitals"),
        pytest.param("Karl Kappa1,\r\n2 Flow Laboratory\r\nThomas M.\r\nTruskett2", ["Karl Kappa", "Thomas M. Truskett"], None, id="name-wrap-kept"),
        pytest.param("Michael P. Howard, Truskett,\r\nThomas M.", TRUSKETT, "byline_not_attested", id="name-wrap-family-first"),
        pytest.param("Michael P. Howard, Thomas M.1\r\nTruskett", TRUSKETT, "byline_not_attested", id="name-wrap-with-a-marker"),
        pytest.param("Michael P. Howard, Thomas\r\nM.\r\nTruskett", TRUSKETT, "byline_not_attested", id="name-wrapped-twice"),
        pytest.param("Lena Lambda\r\nMia Mu", ["Lena Lambda Mia Mu"], "byline_not_attested", id="name-wrap-after-a-whole-person"),
        pytest.param(
            "Ayya Alieva,1 Qing Wang,1 Michael P. Brenner,1, 2 and Stephan Hoyer1, †",
            ["Ayya Alieva", "Qing Wang", "Michael P. Brenner", "Stephan Hoyer"],
            None,
            id="comma-glued-to-a-run",
        ),
        pytest.param("Changjian Zhou,‡\r\n, Negin Yousefpour,‡", ["Changjian Zhou", "Negin Yousefpour"], None, id="comma-glued-to-a-symbol"),
        pytest.param("Karl Kappa,1Lambda", ["Karl Kappa"], "byline_not_attested", id="comma-run-glued-to-a-letter"),
        pytest.param(f"{WINOVICH}\r\n{MARKS}", ["Nick Winovich", "Mitchell Daneker", "Guang Lin"], None, id="letters-after-a-symbol"),
        pytest.param(
            f"Robert A. Van Gordera{STAR}, Lena Lambdab\r\n{MARKS}", ["Robert A. Van Gorder", "Lena Lambda"], None, id="letter-before-a-symbol"
        ),
        pytest.param(f"Guang Lin{STAR}q\r\n{MARKS}", ["Guang Lin"], "byline_not_attested", id="letter-the-page-prints-no-mark"),
        pytest.param("Sicen Guo,\r\nQijun Chen Senior Member, IEEE, Rui Fan", GUO, None, id="ieee-grade-without-its-comma"),
        pytest.param("Sicen Guo,\r\nQijun Chen\r\nSenior Member, IEEE, Rui Fan", GUO, "byline_not_attested", id="ieee-grade-on-the-next-line"),
        pytest.param("Sicen Guo,\r\nQijun Chen Senior Member IEEE, Rui Fan", GUO, "byline_not_attested", id="ieee-grade-off-the-list"),
        pytest.param("Jun Choi, S.M.ASCE1, and Ravi Kumar, Aff. M. ASCE2", CHOI, None, id="asce-grades"),
        pytest.param("Jun Choi, M.ASME1, and Ravi Kumar", CHOI, "byline_not_attested", id="asme-grade"),
        pytest.param("Jun Choi, P.E., and Ravi Kumar", CHOI, "byline_not_attested", id="professional-engineer"),
    ],
)
def test_the_byline_forms_of_the_third_run_attest_while_each_keeps_its_guard(printed: str, displays: Sequence[str], reason: str | None) -> None:
    quote = " ".join(printed.partition("\r\na Institute")[0].split())  # the byline without the affiliations below it
    _decided(_byline(printed, quote, *displays), reason)


@pytest.mark.parametrize(
    ("identified", "names", "stored", "reason"),
    [
        pytest.param("Karl KAPPA", [{"family": "Kappa", "given": "Karl"}], "Karl Kappa", None, id="all-capitals-identified-keeps-the-candidate"),
        pytest.param("Karl KAPPA", [{"family": "KAPPA", "given": "Karl"}], None, "invalid_bundle", id="all-capitals-candidate-stays-refused"),
    ],
)
def test_an_identified_name_in_all_capitals_gives_no_casing(
    identified: str, names: list[dict[str, Any]], stored: str | None, reason: str | None
) -> None:
    project = _with(KAPPA, authors=[identified, "Lena Lambda", "Mia Mu"])
    result = _bundle(correct(PUBLISHED, names=[*names, *PUBLISHED["names"][1:]]), project=project)
    _decided(result, reason)
    if stored is not None:
        assert isinstance(result, model.Gated)
        assert isinstance(result.value, dict)
        assert result.value["authors"][0] == stored


@pytest.mark.parametrize(
    ("value", "printed", "displays", "identified"),
    [
        pytest.param(PUBLISHED, "Lena M.\nMia Mu", ["Lena M. Mia Mu"], ["Lena M.", "Mia Mu"], id="identified-authors-on-both-lines"),
        pytest.param(PUBLISHED, "Prince\nMia Mu", ["Prince Mia Mu"], ["Prince", "Mia Mu"], id="an-identified-mononym-above"),
        pytest.param(PUBLISHED, "Jean Pierre\nDupont", ["Jean-Pierre Dupont"], ["Jean-Pierre Dupont"], id="two-printed-words-above"),
        pytest.param(PUBLISHED, "Jean-\nPierre\nDupont", ["Jean-Pierre Dupont"], ["Jean-Pierre Dupont"], id="a-hyphen-break-beside-it"),
        pytest.param(OTHER, "Thomas M.-\nJ.\nTruskett", ["Thomas Truskett"], ["Thomas Truskett"], id="a-hyphen-break-in-a-wider-form"),
    ],
)
def test_a_name_wrap_holds_one_break_after_one_printed_word_or_an_initial_and_joins_no_identified_authors(
    value: dict[str, Any], printed: str, displays: list[str], identified: list[str]
) -> None:
    bundle = correct(value, names=_names(*displays), byline_quote=TITLE_PAGE | {"quote": " ".join(printed.split())})
    _decided(_bundle(bundle, project=_with(KAPPA, authors=identified), given=_below(printed)), "byline_not_attested")


@pytest.mark.parametrize(
    ("printed", "reason"),
    [
        pytest.param("Karl\nKappa1\n1 Lattice Institute\nMia\nMu2", None, id="wraps-around-a-dropped-line"),
        pytest.param("Karl\nKappa\nKarl\nKappa\nLena Lambda", "byline_not_attested", id="wraps-before-a-left-out-person"),
    ],
)
def test_the_lines_of_every_wrapped_person_are_kept_counted_from_the_wrap_before(printed: str, reason: str | None) -> None:
    _decided(_byline(printed, " ".join(printed.split()), *THREE[::2], project=_with(KAPPA, authors=list(THREE[::2]))), reason)


@pytest.mark.parametrize(
    ("printed", "quote", "displays", "identified", "reason"),
    [
        pytest.param("Karl Kappa,12Mia Mu", None, THREE[::2], THREE[::2], None, id="comma-glued-before-a-leading-mark"),
        pytest.param("Karl Kappa Member,\nIEEE", None, THREE[:1], THREE[:1], "byline_not_attested", id="grade-without-its-comma-across-a-line-break"),
        pytest.param("Karl Kappa\n(Member, IEEE)", None, THREE[:1], THREE[:1], None, id="grade-in-parentheses-on-the-next-line"),
        pytest.param(  # the identified list goes on below the quoted name, its line a grade's words alone
            "Karl Kappa\nSenior Member, IEEE",
            "Karl Kappa",
            THREE[:1],
            ("Karl Kappa", "Senior Member", "Ieee"),
            "byline_not_attested",
            id="grade-alone-below",
        ),
    ],
)
def test_a_comma_run_takes_its_whole_mark_and_a_grade_without_its_comma_stays_after_a_name_on_its_line(
    printed: str, quote: str | None, displays: Sequence[str], identified: Sequence[str], reason: str | None
) -> None:
    _decided(_byline(printed, quote or " ".join(printed.split()), *displays, project=_with(KAPPA, authors=list(identified))), reason)


@pytest.mark.parametrize(
    ("value", "printed", "displays", "identified"),
    [
        pytest.param(OTHER, "Karl KAPPA", ["Karl Kappa"], ["Karl KAPPA"], id="another-version-keeping-the-name"),
        pytest.param(PUBLISHED, "Karl KAPPA Mia Mu", ["Karl Kappa", "Mia Mu"], ["Karl KAPPA", "Mia Mu"], id="whitespace-alone-between-the-persons"),
    ],
)
def test_an_identified_name_in_all_capitals_counts_as_the_identified_list_in_its_conventional_casing(
    value: dict[str, Any], printed: str, displays: list[str], identified: list[str]
) -> None:
    bundle = correct(value, names=_names(*displays), byline_quote=TITLE_PAGE | {"quote": printed})
    result = _bundle(bundle, project=_with(KAPPA, authors=identified), given=_below(printed))
    _decided(result, None)
    assert isinstance(result, model.Gated)
    assert isinstance(result.value, dict)
    assert result.value["authors"] == displays  # the candidate's conventional casing stored


@pytest.mark.parametrize(
    ("page", "reason"),
    [
        pytest.param(
            f"Lattice Studies\nLATTICE MODELS OF GRANULAR FLOW: A REVIEW\nKarl Kappa, Lena Lambda and Mia Mu\n{CITED}{LINKED}", None, id="title-block"
        ),
        pytest.param(f"Lattice Studies\n{CITED}{LINKED}", "byline_not_attested", id="only-the-box"),
    ],
)
def test_a_byline_and_title_in_a_to_cite_box_neither_attest_nor_refuse(page: str, reason: str | None) -> None:
    bundle = correct(PUBLISHED, byline_quote=TITLE_PAGE | {"quote": "Karl Kappa, Lena Lambda and Mia Mu"})
    _decided(_bundle(bundle, given=_paged(page, *PAGES[KAPPA][1:])), reason)


NAME = layout.Font(10.0, "Times-Bold", 700)
SMALL = layout.Font(8.0, "Times-Roman", 400)  # 2 pt smaller than the names
LIGHT = layout.Font(10.0, "Times-Roman", 400)  # as large, the names 1.75 times as heavy
LARGER = layout.Font(10.25, "Times-Roman", 400)  # a quarter point larger than the names and lighter
MARKER = layout.Font(14.0, "Times-Roman", 400)  # a marker set larger than the names


@dataclasses.dataclass(frozen=True)
class Row:
    """A row of a built page: its text and font, left edge, wide gaps in em after a word, words in another font and baseline.

    `glyphs` sets single characters, by word index and character index, in another font than their word's.
    """

    text: str
    font: layout.Font
    left: float = 50.0
    wide: Mapping[int, float] = MappingProxyType({})
    fonts: Mapping[int, layout.Font] = MappingProxyType({})
    baseline: float | None = None  # None: 14 pt below the row before
    glyphs: Mapping[tuple[int, int], layout.Font] = MappingProxyType({})


LAID_HEAD = [Row("Lattice Studies 12 (2004) 1-9", SMALL), Row("LATTICE MODELS OF GRANULAR FLOW: A REVIEW", layout.Font(14.0, "Times-Bold", 700))]
LAID_TAIL = [Row("Published online 12 March 2004, received 3 May 2003.", SMALL), Row("Abstract. Lattice models resolve granular flow.", LIGHT)]


def _laid_out(rows: Sequence[Row]) -> tuple[str, layout.PageLayout]:
    """Return a page text of the rows and its layout: letters half an em wide, words 0.3 em apart but the wide gaps.

    A row of whitespace alone (a nonbreaking space) is a line without words, box, baseline or font, as the layout gives one.
    """
    lines, start = [], 0
    for number, row in enumerate(rows):
        baseline = 700.0 - 14 * number if row.baseline is None else row.baseline
        words, x = [], row.left
        for index, word in enumerate([] if row.text.isspace() else row.text.split(" ")):
            offset, font = start + sum(len(part) + 1 for part in row.text.split(" ")[:index]), row.fonts.get(index, row.font)
            box = (x, baseline, x + 0.5 * font.size * len(word), baseline + font.size)
            words.append(layout.Word(offset, offset + len(word), box, font, tuple(row.glyphs.get((index, at), font) for at in range(len(word)))))
            x = words[-1].box[2] + row.wide.get(index, 0.3) * font.size
        if words:
            box = (words[0].box[0], baseline, words[-1].box[2], max(word.box[3] for word in words))
            lines.append(layout.Line(start, start + len(row.text), box, baseline, row.font, tuple(words)))
        else:
            lines.append(layout.Line(start, start + len(row.text), None, None, None, ()))
        start += len(row.text) + 1
    page = "\n".join(row.text for row in rows)
    return page, layout.PageLayout(page, tuple(lines))


def _viewed(
    rows: Sequence[Row], quote: str, *displays: str, laid: bool = True, framed: bool = True, **changes: object
) -> model.Gated | model.Refused:
    """Return KAPPA's bundle judged on a page of the rows (framed by head and tail), its byline quote, names and changes, laid out or not."""
    page, found = _laid_out([*LAID_HEAD, *rows, *LAID_TAIL] if framed else rows)
    given = {**TEXTS, KAPPA: text.PageTexts(SHA[KAPPA], (page, *PAGES[KAPPA][1:]), BINDING.extractor, "f" * 64)}
    bundle = model.Candidate.model_validate(correct(PUBLISHED, names=_names(*displays), byline_quote=TITLE_PAGE | {"quote": quote}, **changes))
    built = manifest.build_manifest(PROJECT, KAPPA, given[KAPPA], "metadata")
    return gate.gate(PROJECT, built, bundle, given, layouts={KAPPA: (found, None)} if laid else {}, run="run-1", group="g1")


STUDIO = Row("Walt Disney Animation Studios", SMALL)
COLUMNS = [Row("Karl Kappa", NAME), STUDIO, Row("Lena Lambda", NAME), Row("Flow Studios", LIGHT), Row("Mia Mu", NAME)]
GUTTERS = [Row("Karl Kappa Lena Lambda Mia Mu", NAME, wide={1: 3.0, 3: 3.0})]
SPACED = Row("Karl Kappa Lena Lambda", NAME, wide={1: 3.0})  # two persons apart by a gutter
KARL_STUDIO_MIA = "Karl Kappa\nWalt Disney Animation Studios\nMia Mu"


def _quoted(*rows: Row) -> str:
    return "\n".join(row.text for row in rows)


def test_annotation_lines_between_the_names_drop_on_the_layout_view_and_the_locator_keeps_the_quote() -> None:
    quote = _quoted(*COLUMNS)
    _decided(_viewed(COLUMNS, quote, *THREE, laid=False), "byline_not_attested")  # the page's text alone: no sign on the lines
    result = _viewed(COLUMNS, quote, *THREE)
    assert isinstance(result, model.Gated), result
    assert isinstance(result.value, dict)
    assert result.value["bibliography"]["byline"]["quote"] == quote


@pytest.mark.parametrize(
    ("rows", "quote", "displays", "reason"),
    [
        pytest.param(GUTTERS, GUTTERS[0].text, THREE, None, id="gutters"),
        pytest.param(GUTTERS, GUTTERS[0].text, ("Karl Kappa", "Mia Mu", "Lena Lambda"), "byline_not_attested", id="order"),
        pytest.param([Row(GUTTERS[0].text, NAME, wide={0: 3.0})], GUTTERS[0].text, THREE, "byline_not_attested", id="inside-a-name"),
        pytest.param(  # gaps of 1.2 em beside 0.5 em: no clear gutter
            [Row(GUTTERS[0].text, NAME, wide={0: 0.5, 1: 1.2, 2: 0.5, 3: 1.2, 4: 0.5})],
            GUTTERS[0].text,
            THREE,
            "byline_not_attested",
            id="not-bimodal",
        ),
        pytest.param(  # a left-out person printed in the name font below the quote
            [*COLUMNS[:2], *COLUMNS[4:], COLUMNS[2]], KARL_STUDIO_MIA, ("Karl Kappa", "Mia Mu"), "byline_not_attested", id="left-out-person"
        ),
        pytest.param(  # a running title in a small font inside the author region is no annotation line
            [*COLUMNS[:4], Row("LATTICE MODELS OF GRANULAR FLOW: A REVIEW", SMALL), COLUMNS[4]],
            _quoted(*COLUMNS[:4], Row("LATTICE MODELS OF GRANULAR FLOW: A REVIEW", SMALL), COLUMNS[4]),
            THREE,
            "byline_not_attested",
            id="title-line",
        ),
        pytest.param(  # the name font is the first person's, not that of a marker set apart and larger
            [Row("* Karl Kappa", NAME, fonts={0: MARKER}), Row("Lena Lambda", NAME)],
            "* Karl Kappa",
            ["Karl Kappa"],
            "byline_not_attested",
            id="marker-font",
        ),
        pytest.param(  # a smaller line holding a person in the name font
            [Row("Karl Kappa", NAME), Row("Lena Lambda, Walt Disney Animation Studios", SMALL, fonts={0: NAME, 1: NAME}), Row("Mia Mu", NAME)],
            "Karl Kappa\nLena Lambda, Walt Disney Animation Studios\nMia Mu",
            ("Karl Kappa", "Mia Mu"),
            "byline_not_attested",
            id="name-font-words",
        ),
        pytest.param(  # lighter but a quarter point larger than the names
            [Row("Karl Kappa", NAME), Row("Lena Lambda", LARGER), Row("Mia Mu", NAME)],
            "Karl Kappa\nLena Lambda\nMia Mu",
            ("Karl Kappa", "Mia Mu"),
            "byline_not_attested",
            id="larger-and-lighter",
        ),
        pytest.param(  # a line break between two complete persons, never joined into one
            [Row("Karl Kappa, Lena Lambda", NAME), Row("Mia Mu", NAME)],
            "Karl Kappa, Lena Lambda\nMia Mu",
            ("Karl Kappa", "Lena Lambda Mia Mu"),
            "byline_not_attested",
            id="no-join",
        ),
        pytest.param(  # a line break inside a person printed `family, given`, which no wrap admits, never joined
            [Row("Karl Kappa, Lambda,", NAME), Row("Lena", NAME)],
            "Karl Kappa, Lambda,\nLena",
            ("Karl Kappa", "Lena Lambda"),
            "byline_not_attested",
            id="no-join-family-given",
        ),
        pytest.param(  # the later row on the earlier one's baseline but left of it
            [
                Row("Karl Kappa", NAME, left=250.0, baseline=600.0),
                Row(STUDIO.text, SMALL, left=250.0, baseline=588.0),
                Row("Lena Lambda", NAME, baseline=600.0),
            ],
            "Karl Kappa\nWalt Disney Animation Studios\nLena Lambda",
            ("Karl Kappa", "Lena Lambda"),
            "byline_not_attested",
            id="moved-column",
        ),
        pytest.param(  # the later row on the earlier one's baseline and right of it
            [Row("Karl Kappa", NAME, baseline=600.0), Row(STUDIO.text, SMALL, baseline=588.0), Row("Lena Lambda", NAME, left=250.0, baseline=600.0)],
            "Karl Kappa\nWalt Disney Animation Studios\nLena Lambda",
            ("Karl Kappa", "Lena Lambda"),
            None,
            id="columns-in-order",
        ),
        pytest.param(
            [Row("Karl Kappa", NAME), Row("References", SMALL), Row("Lena Lambda", NAME)],
            "Karl Kappa\nReferences\nLena Lambda",
            ("Karl Kappa", "Lena Lambda"),
            "byline_not_attested",
            id="reference-heading-kept",
        ),
        pytest.param(
            [Row("Karl Kappa", NAME), Row("To cite this article:", SMALL), Row("Lena Lambda", NAME)],
            "Karl Kappa\nTo cite this article:\nLena Lambda",
            ("Karl Kappa", "Lena Lambda"),
            "byline_not_attested",
            id="citation-box-kept",
        ),
        pytest.param(  # a smaller reference heading between two title blocks keeps the flat refusal with its reasons
            [SPACED, Row("References", SMALL), LAID_HEAD[1], SPACED],
            SPACED.text,
            ("Karl Kappa", "Lena Lambda"),
            "title_not_attested: a section heading precedes the title block",
            id="reference-heading-before-a-second-title-block",
        ),
        pytest.param(  # the byline repeated right below in a running head without the gutter must attest too
            [SPACED, Row(SPACED.text, SMALL)], SPACED.text, ("Karl Kappa", "Lena Lambda"), "byline_not_attested", id="running-head-below"
        ),
        pytest.param(  # an en dash at a line end, a hyphen once normalized, which the view joins no more than the page's text
            [Row("Karl Kappa, Le\N{EN DASH}", NAME), Row("na Lambda", NAME, left=80.0)],
            "Karl Kappa, Le\N{EN DASH}\nna Lambda",
            ("Karl Kappa", "Lena Lambda"),
            "byline_not_attested",
            id="no-second-wrap-join",
        ),
        pytest.param(  # left-out persons apart by a spaced bar below the byline form a name line
            [Row("Karl Kappa", NAME), STUDIO, Row("Mia Mu", NAME), Row("Lena Lambda | Zoe Nu", NAME)],
            KARL_STUDIO_MIA,
            ("Karl Kappa", "Mia Mu"),
            "byline_not_attested",
            id="bar-continuation",
        ),
        pytest.param(  # an ORCID with a wrong check character on a line the view would drop
            [Row("Karl Kappa", NAME), Row("[0000-0002-1825-0098]", SMALL), Row("Mia Mu", NAME)],
            "Karl Kappa\n[0000-0002-1825-0098]\nMia Mu",
            ("Karl Kappa", "Mia Mu"),
            "byline_not_attested",
            id="bad-orcid-dropped",
        ),
        pytest.param(  # an ORCID with a doubled bracket on a line the view would drop below the quote, which the text never reads
            [Row("Karl Kappa", NAME), STUDIO, Row("Mia Mu", NAME), Row("((0000-0002-1825-0097)", SMALL)],
            KARL_STUDIO_MIA,
            ("Karl Kappa", "Mia Mu"),
            "byline_not_attested",
            id="doubled-bracket-dropped",
        ),
    ],
)
def test_the_layout_view_separates_at_gutters_but_never_absorbs_a_person(
    rows: list[Row], quote: str, displays: Sequence[str], reason: str | None
) -> None:
    _decided(_viewed(rows, quote, *displays), reason)
    if reason is None:  # the page's text alone refuses what the view attests
        _decided(_viewed(rows, quote, *displays, laid=False), "byline_not_attested")


ENVELOPE = layout.Font(10.0, "MarVoSym", 400)  # the symbol font IEEE and Springer set the corresponding author's envelope in
LARGE_ENVELOPE = layout.Font(14.0, "MarVoSym", 400)  # an envelope larger than the names
LEADING = [Row("B Karl Kappa", NAME, fonts={0: LARGE_ENVELOPE}), Row("Lena Lambda", NAME)]  # an envelope opening the byline as a word
# glued to the initial `A`: its word's dominant font is the envelope's, as the layout gives a tie of letters to the larger
GLUED = [Row("BA Kappa", NAME, fonts={0: LARGE_ENVELOPE}, glyphs={(0, 1): NAME}), Row("Lena Lambda", NAME)]
SMALL_CAPS = layout.Font(8.0, "Times-Bold", 700)  # small capitals made by scaling, each word's initial in the 10 pt name size
CAPITALS = [Row(name, SMALL_CAPS, glyphs={(0, 0): NAME, (1, 0): NAME}) for name in ("KARL KAPPA", "LENA LAMBDA")]


def _stored(result: model.Gated | model.Refused, quote: str, displays: Sequence[str]) -> None:
    """Assert the result gated, storing the names of the displays (without the envelope: family `Lambda`) and the quote as printed."""
    assert isinstance(result, model.Gated), result
    assert isinstance(result.value, dict)
    assert (result.value["authors"], result.value["bibliography"]["names"]) == (list(displays), _names(*displays))
    assert result.value["bibliography"]["byline"]["quote"] == quote


@pytest.mark.parametrize(
    ("printed", "glyphs", "laid", "reason"),
    [
        pytest.param("Karl Kappa, Lena LambdaB, Mia Mu", {(3, 6): ENVELOPE}, True, None, id="glued-to-a-name"),
        pytest.param("Karl Kappa, Lena Lambda, Mia Mu1,2B", {(5, 5): ENVELOPE}, True, None, id="after-a-marker-run"),
        pytest.param("Karl Kappa, Lena Lambda1,2(B), Mia Mu", {(3, 10): ENVELOPE}, True, None, id="in-parentheses"),
        pytest.param("Karl Kappa, Lena LambdaB, Mia Mu", {}, True, "byline_not_attested", id="in-the-name-font"),
        pytest.param(
            "Karl Kappa, Lena LambdaB, Mia Mu", {(3, 6): layout.Font(10.0, "Wingdings", 400)}, True, "byline_not_attested", id="another-symbol-font"
        ),
        pytest.param("Karl Kappa, Lena Lambdab, Mia Mu", {(3, 6): ENVELOPE}, True, "byline_not_attested", id="lower-case"),
        pytest.param("Karl Kappa, Lena LambdaB, Mia Mu", {(3, 6): ENVELOPE}, False, "byline_not_attested", id="without-layout"),
    ],
)
def test_the_layout_view_reads_a_b_in_the_envelope_font_as_the_envelope_marker(
    printed: str, glyphs: Mapping[tuple[int, int], layout.Font], *, laid: bool, reason: str | None
) -> None:
    result = _viewed([Row(printed, NAME, glyphs=glyphs)], printed, *THREE, laid=laid)
    _decided(result, reason)
    if reason is None:
        _stored(result, printed, THREE)


@pytest.mark.parametrize(
    ("rows", "quote", "displays", "reason"),
    [
        pytest.param(LEADING, LEADING[0].text, ["Karl Kappa"], "byline_not_attested", id="leading-envelope-above-a-left-out-person"),
        pytest.param(LEADING, _quoted(*LEADING), ["Karl Kappa", "Lena Lambda"], None, id="leading-envelope"),
        pytest.param(GLUED, GLUED[0].text, ["A Kappa"], "byline_not_attested", id="envelope-glued-to-the-initial-above-a-left-out-person"),
        pytest.param(GLUED, _quoted(*GLUED), ["A Kappa", "Lena Lambda"], None, id="envelope-glued-to-the-initial"),
        pytest.param(  # no envelope: the word's dominant font, not its larger initial's, so the left-out line is no annotation
            CAPITALS, CAPITALS[0].text, ["Karl Kappa"], "byline_not_attested", id="scaled-small-capitals-above-a-left-out-person"
        ),
        pytest.param(  # a line of a nonbreaking space alone inside the quote, a layout line without words
            [Row("Karl Kappa, Lena LambdaB,", NAME, glyphs={(3, 6): ENVELOPE}), Row("\N{NO-BREAK SPACE}", NAME), Row("Mia Mu", NAME)],
            "Karl Kappa, Lena LambdaB,\nMia Mu",
            THREE,
            None,
            id="line-without-words",
        ),
    ],
)
def test_the_envelope_is_no_letter_of_the_first_person_and_a_line_without_words_takes_no_edit(
    rows: list[Row], quote: str, displays: Sequence[str], reason: str | None
) -> None:
    result = _viewed(rows, quote, *displays)
    _decided(result, reason)
    if reason is None:
        _stored(result, quote, displays)


BOX = "To cite this article: LATTICE MODELS OF GRANULAR FLOW: A REVIEW"  # a citation box printing the title, a blank line closing it


@pytest.mark.parametrize("laid", [False, True], ids=["text", "layout"])
@pytest.mark.parametrize(
    ("head", "changes", "refused"),
    [
        pytest.param([BOX], {"title_quote": f"Lattice Studies {BOX}"}, True, id="title-quote-into-the-box"),
        pytest.param(  # the same title printed above the box, the title quote reaching into it alike
            [LAID_HEAD[1].text, BOX], {"title_quote": f"Lattice Studies {LAID_HEAD[1].text} {BOX}"}, False, id="title-above-the-box"
        ),
        pytest.param(  # a title ending in "To", its span reaching the box's first word
            ["LATTICE MODELS OF GRANULAR FLOW: A GUIDE", "To cite this article: Lattice Studies 12 (2004)"],
            {"title": "Lattice Models of Granular Flow: A Guide To", "title_quote": "LATTICE MODELS OF GRANULAR FLOW: A GUIDE To"},
            True,
            id="title-span-into-the-box",
        ),
    ],
)
def test_a_title_span_on_a_line_of_a_citation_box_attests_no_title_and_anchors_no_byline(
    head: list[str], changes: dict[str, str], *, refused: bool, laid: bool
) -> None:
    rows = [Row(line, SMALL) for line in ("Lattice Studies", *head, "")] + [Row("Karl Kappa", NAME), Row("Published online 12 March 2004", SMALL)]
    quotes = {name: TITLE_PAGE | {"quote": quote} if name.endswith("_quote") else quote for name, quote in changes.items()}
    result = _viewed(rows, "Karl Kappa", "Karl Kappa", laid=laid, framed=False, **quotes)
    if not refused:
        assert isinstance(result, model.Gated), result
    else:  # the title and the byline refused alike, the layout view no exception
        assert isinstance(result, model.Refused), result
        assert {reason.split(":")[0] for reason in result.reasons} == {"title_not_attested", "byline_not_attested"}, result.reasons


R5 = [Row("Karl Kappa", NAME), Row("To cite this article: University Press", SMALL), Row("Lena Lambda", NAME)]  # Lena in the box
OTHER_VERSION: dict[str, Any] = {"version": "other", "title": OTHER["title"], "year": OTHER["year"], "title_quote": None, "year_quote": None}


@pytest.mark.parametrize("laid", [False, True], ids=["text", "layout"])
@pytest.mark.parametrize(
    ("rows", "changes"),
    [
        pytest.param(R5, {}, id="into-a-box-to-the-page-end"),  # the flat grammar drops the box's first line as an affiliation line
        pytest.param([*R5[:2], Row("", SMALL), R5[2]], {}, id="across-a-one-line-box"),  # a blank line closing the box
        pytest.param(R5, OTHER_VERSION, id="another-version"),
    ],
)
def test_a_byline_occurrence_reaching_into_a_citation_box_refuses_the_byline(rows: list[Row], changes: dict[str, Any], *, laid: bool) -> None:
    result = _viewed(rows, _quoted(*rows), "Karl Kappa", "Lena Lambda", laid=laid, **changes)
    assert isinstance(result, model.Refused), result
    assert {reason.split(":")[0] for reason in result.reasons} == {"byline_not_attested"}, result.reasons  # the title still attested


def test_a_byline_occurrence_reaching_into_a_citation_box_refuses_also_beside_one_that_attests() -> None:
    block = [*LAID_HEAD, Row("Karl Kappa", NAME), Row("To", NAME), *LAID_TAIL]  # a person named To, the title block attesting alone
    _decided(_viewed(block, "Karl Kappa\nTo", "Karl Kappa", "To", laid=False, framed=False), None)
    boxed = [*block, *R5[:2]]  # the quote again below, its "To" opening a citation box: refused, never left uncounted
    _decided(_viewed(boxed, "Karl Kappa\nTo", "Karl Kappa", "To", laid=False, framed=False), "byline_not_attested")


def _materialize(candidate: dict[str, Any], item_id: str, project: store.Project = PROJECT) -> tuple[Any, list[Any]]:
    found = manifest.build_manifest(project, ALPHA, texts(ALPHA))
    item = next(entry for entry in found.items if entry.id == item_id)
    return gate.materialize(
        project, item, project.works[ALPHA], model.Candidate.model_validate(candidate), TEXTS, layouts={}, run="run-1", decided_by="arbiter"
    )


def test_materialize_resolves_the_covered_alternatives_and_keeps_the_previous_value() -> None:
    record, audit = _materialize(
        {"item": "claims.result", "action": "correct", "value": {"text": "Mass is exact"}, "quotes": [MASS]}, "claims.result"
    )
    assert [entry.action for entry in audit] == ["alternative_resolved", "corrected"]
    assert [reading.field for reading in audit[0].readings] == ["claims.result.text"]
    assert isinstance(audit[1].previous, dict)
    assert (audit[1].previous["text"], audit[1].decided_by, audit[1].run) == ("Mass is conserved", "arbiter", "run-1")
    assert record.claims.result.text == "Mass is exact"
    assert "claims.result.text" not in [alternative.field for alternative in record.alternatives]


def test_materialize_removes_the_covered_alternative_compared_as_json() -> None:
    page = {"field": "relations[r1].citing.page", "source": GRAPH}
    project = _variant(lambda data: data["alternatives"].extend([page | {"value": True}, page | {"value": 1}]))  # equal in Python: True == 1
    item = next(entry for entry in manifest.build_manifest(project, ALPHA, texts(ALPHA)).items if entry.id == "relations[r1]")
    covering = item.model_copy(update={"readings": [reading for reading in item.readings if reading.index == 6]})  # only the one with 1
    keep = model.Candidate.model_validate({"item": "relations[r1]", "action": "keep", "quotes": [PREMISE]})
    record, audit = gate.materialize(project, covering, project.works[ALPHA], keep, TEXTS, layouts={}, run="run-1", decided_by="arbiter")
    assert model.canonical_json([alternative.value for alternative in record.alternatives[5:]]) == "[true]"
    assert (audit[0].action, model.canonical_json([alternative.value for alternative in audit[0].readings])) == ("alternative_resolved", "[1]")


def test_a_keep_audits_the_evidence_it_replaces_and_an_unchanged_keep_writes_nothing() -> None:
    keep = {"item": "claims.result", "action": "keep", "quotes": [MASS]}
    record, audit = _materialize(keep, "claims.result")
    replaced = [(entry.previous, entry.reason) for entry in audit if entry.action == "corrected"]
    previous = PROJECT.works[ALPHA].claims.result.model_dump(mode="json")  # with its locator and supporting quote
    assert replaced == [(previous, "evidence replaced by the review of claims.result")]
    assert _materialize(keep, "claims.result", dataclasses.replace(PROJECT, works={**PROJECT.works, ALPHA: record}))[1] == []


def test_a_cell_correction_keeps_the_previous_code_label_locator_and_supporting_quotes() -> None:
    _, audit = _materialize({"item": "matrix.cells.mass", "action": "correct", "value": {"code": "?"}, "search": "s"}, "matrix.cells.mass")
    locator = schema.Locator.model_validate(UNVERIFIED).model_dump(mode="json")
    assert (audit[-1].action, audit[-1].previous) == ("corrected", {"code": "R", "label": None, "locator": locator, "supporting": [locator]})


def test_a_reviewed_empty_cell_is_written_as_null_so_its_check_digest_resolves() -> None:
    record, _ = _materialize({"item": "matrix.cells.energy", "action": "keep", "search": "no energy model"}, "matrix.cells.energy")
    assert record.matrix.cells["energy"] is None
    assert len(checks.item_digest(record, "matrix.cells.energy", checks.binding(texts(ALPHA)))) == 64


def test_materialize_drops_the_checks_of_a_removed_path_and_a_retarget_clears_cited() -> None:
    record, audit = _materialize({"item": "application_evidence[e1]", "action": "remove"}, "application_evidence[e1]")
    assert (record.application_evidence, record.checks, [entry.action for entry in audit]) == ([], [], ["removed"])
    retarget = {"item": "relations[r1]", "action": "correct", "value": {"role": "cites", "target": GAMMA, "detail": "d"}, "quotes": [PREMISE]}
    record, audit = _materialize(retarget, "relations[r1]")
    assert record.relations[0].cited is None
    assert [(entry.field, entry.action) for entry in audit] == [("relations[r1]", "corrected"), ("relations[r1].cited", "corrected")]
    assert "target changed" in audit[1].reason


# ---------------------------------------------------------------- the screening pass
CANDIDATE_ABSTRACT = "We learn a Neural Operator for granular flow. Mass is conserved exactly."
SCREENED = manifest.build_screening_manifest(
    schema.Candidate.model_validate(
        {"id": "W1", "title": "T", "abstract": CANDIDATE_ABSTRACT, "discoveries": [{"run": "s", "route": "seed", "level": 0}]}
    ),
    PROJECT.settings.model_copy(update={"inclusion_criteria": ["Uses a neural operator", "Conserves a quantity"]}),
)
OPERATOR = {"criterion": 0, "text": "It learns an operator", "quote": "Neural Operator"}
MASS_KEPT = {"criterion": 1, "text": "Mass stays", "quote": "Mass is conserved exactly."}


def _screen(value: object, **fields: object) -> model.Gated | model.Refused:
    candidate = model.Candidate.model_validate({"item": manifest.SCREENING, "action": "correct", "value": value} | fields)
    return gate.gate(PROJECT, SCREENED, candidate, {}, layouts={}, run="r1", group="g1")


@pytest.mark.parametrize(
    ("value", "fields"),
    [
        pytest.param({"outcome": "include", "reasons": [OPERATOR, MASS_KEPT]}, {}, id="include"),
        pytest.param({"outcome": "exclude", "reasons": [OPERATOR]}, {}, id="exclude"),
        pytest.param({"outcome": "insufficient_evidence", "reasons": []}, {}, id="insufficient-evidence-without-reason"),
    ],
)
def test_a_screening_decision_is_gated_without_binding(value: dict[str, Any], fields: dict[str, Any]) -> None:
    result = _screen(value, **fields)
    assert isinstance(result, model.Gated)
    assert (result.value, result.binding) == (value, None)


@pytest.mark.parametrize(
    ("value", "fields", "reason"),
    [
        pytest.param({"outcome": "include", "reasons": [OPERATOR]}, {"action": "keep"}, "only correct", id="another-action"),
        pytest.param({"outcome": "include", "reasons": [OPERATOR]}, {"search": "abstract"}, "surplus search", id="a-search"),
        pytest.param({"outcome": "include", "reasons": [OPERATOR]}, {"quotes": [MASS]}, "surplus quotes", id="a-pdf-quote"),
        pytest.param({"outcome": "include", "reasons": [OPERATOR]}, {"cited": MASS}, "surplus cited", id="a-cited-quote"),
        pytest.param({"outcome": "include", "reasons": [OPERATOR]}, {"premise": MASS}, "surplus premise", id="a-premise"),
        pytest.param({"outcome": "include", "reasons": [OPERATOR]}, {"readings": [0]}, "surplus readings", id="readings"),
        pytest.param({"outcome": "include", "reasons": [OPERATOR]}, {"proposal": "n1"}, "surplus proposal", id="a-proposal-id"),
        pytest.param({"outcome": "include", "reasons": [OPERATOR]}, {"reason": "Off topic"}, "surplus reason", id="a-reason"),
        pytest.param({"outcome": "maybe", "reasons": [OPERATOR]}, {}, "value outcome", id="another-outcome"),
        pytest.param({"outcome": "include", "reasons": []}, {}, "include needs at least one reason", id="include-without-reason"),
        pytest.param({"outcome": "exclude", "reasons": []}, {}, "exclude needs at least one reason", id="exclude-without-reason"),
        pytest.param({"outcome": "include", "reasons": [OPERATOR | {"criterion": 2}]}, {}, "criterion 2 is no index", id="out-of-range"),
        pytest.param({"outcome": "include", "reasons": [OPERATOR | {"criterion": -1}]}, {}, "greater than or equal to 0", id="negative"),
        pytest.param({"outcome": "include", "reasons": [OPERATOR | {"criterion": True}]}, {}, "valid integer", id="a-bool"),
        pytest.param({"outcome": "include", "reasons": [OPERATOR | {"criterion": "0"}]}, {}, "valid integer", id="a-string"),
        pytest.param({"outcome": "include", "reasons": [OPERATOR, OPERATOR | {"text": "again"}]}, {}, r"more than once: \[0\]", id="repeated"),
        pytest.param({"outcome": "include", "reasons": [OPERATOR | {"text": " "}]}, {}, "value reasons.0.text", id="blank-text"),
        pytest.param({"outcome": "include", "reasons": [OPERATOR | {"quote": "\n"}]}, {}, "value reasons.0.quote", id="blank-quote"),
        pytest.param({"outcome": "include", "reasons": [OPERATOR | {"quote": "neural operator"}]}, {}, "not stand literally", id="other-case"),
        pytest.param({"outcome": "include", "reasons": [OPERATOR | {"quote": "Mass is  conserved"}]}, {}, "not stand literally", id="other-spacing"),
        pytest.param({"outcome": "include", "reasons": [OPERATOR | {"extra": 1}]}, {}, "value reasons.0.extra", id="an-unknown-field"),
    ],
)
def test_a_screening_decision_outside_the_closed_list_is_refused(value: dict[str, Any], fields: dict[str, Any], reason: str) -> None:
    result = _screen(value, **fields)
    assert isinstance(result, model.Refused)
    assert any(re.search(reason, entry) for entry in result.reasons), result.reasons
