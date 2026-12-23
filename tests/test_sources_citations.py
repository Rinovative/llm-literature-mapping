"""Tests of the proposal of citation links (`sources_citations`) on invented works, page texts and a fake transport without network.

Responsibilities:
  - Check that a title cut by line numbers, hyphenation and a control character is found on its page with a quote the quote
    check confirms, without the control character and at most 200 characters long
  - Check what is not proposed: a title without its author, one in another author's entry, a title before the references
    or in a PDF without a reference heading (named), a pair with a stored relation of another role
  - Check that of titles that start alike the longest wins, that another part or number is open and never proposed, and
    that works with equal titles are told apart by the entry's year, else open
  - Check that a short title without its year, an entry with another year and a hit the quote check does not confirm are open
  - Check that a stored `cites` relation without a confirmed quote is proven under its id, or listed with its reason, that
    a confirmed one and one beside another role keep the pair out, and that `store` files the quote with id and detail kept
  - Check the command's run: the pairs OpenAlex names (proven, with and without page texts), the keys that limit the pairs,
    the files written, the project's works unchanged, and that `store` verifies every quote of the update file

Design principles:
  - `match` is tested on page texts given as strings; the run on a small project whose page texts lie in the cache
  - The mount table is a file of the test naming the root as local, so the project lock is taken on any machine

This module does NOT:
  - Test the quote check, the title letters or the heading rule themselves (their own tests)
"""

import hashlib
import json
import urllib.parse
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
import yaml

from literature_evidence_map import cli, common, evidence
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store
from literature_evidence_map.project import project_update as update
from literature_evidence_map.sources import sources_citations as citations
from literature_evidence_map.sources import sources_http as http

CITING, CITED = "2022_Adler_Survey_of_drifting", "2015_Brandt_Estimating_the_drift"
TITLE = "Estimating the drift of floating markers in shallow channels"
ENTRY = f"[1] Brandt, C., Moser, D.: {TITLE}. J. Flow 3, 2015.\n"
UNVERIFIED = {"status": "unverified", "source": {"artifact": "graph", "ref": "edges/1"}}


def _work(key: str, title: str, author: str, year: int, **metadata: object) -> schema.Work:
    label = f"{author.rsplit(maxsplit=1)[-1]} ({year})"
    data = {"title": title, "citation_label": label, "authors": [author, "Dora Moser"], "year": year, **metadata}
    return schema.Work.model_validate({"key": key, "legacy_id": key, "metadata": data, "classification": {"core": True}, "display": {"title": title}})


def _works(*others: schema.Work) -> dict[str, schema.Work]:
    works = (_work(CITING, "Survey of drifting markers", "Ann Adler", 2022), _work(CITED, TITLE, "Carl Brandt", 2015), *others)
    return {work.key: work for work in works}


def _match(references: str, *others: schema.Work) -> citations.Links:
    return citations.match(_works(*others), {CITING: ("Survey of drifting markers", f"Text.\nReferences\n{references}")})


def _pairs(links: tuple[citations.Link, ...]) -> list[tuple[str, str]]:
    return [(link.citing, link.cited) for link in links]


def test_a_title_cut_by_line_numbers_hyphenation_and_a_control_character_is_proven_on_its_page() -> None:
    cut = "[7] Brandt, C., Moser, D. \x012015. Estimating the drift of float-\r\n412\r\ning markers in shal-\r\nlow channels. J. Flow 3.\r\n"
    pages = ("Survey of drifting markers", "Text.\r\nReferences\r\n[1] Nobody.\r\n", cut)
    (link,) = citations.match(_works(), {CITING: pages}).proven
    assert (link.citing, link.cited, link.page) == (CITING, CITED, 3)
    assert link.quote == "Estimating the drift of float- 412 ing markers in shallow channels."
    assert evidence.quotes.verify_quote(link.quote, pages, 3).status == "verified_normalized"


def test_a_long_entry_is_cut_to_200_characters_at_word_ends_and_keeps_its_title() -> None:
    names = ", ".join(f"Partner{letter} X." for letter in "abcdefghijkl")
    (link,) = _match(f"[1] Brandt, C., {names}: {TITLE}. J. Flow 3, 2015.\n").proven
    assert len(link.quote) <= 200
    assert link.quote.endswith(f"X.: {TITLE}.")
    assert link.quote.startswith(("Partner", "X."))


@pytest.mark.parametrize(
    "references",
    [
        f"[1] {TITLE}. J. Flow 3, 2015.\n",
        f"[1] Brandtner, C.: {TITLE}. J. Flow 3, 2015.\n",
        f"[1] Brandt, C.: Other work. J. Flow 1, 2011\n[2] Keller, F.: {TITLE}. J. Flow 3, 2015.\n",
        f"Brandt, C.: Other work. J. Flow 1, 2011.\nKeller, F.: {TITLE}. J. Flow 3, 2015.\n",
    ],
    ids=["author-missing", "longer-surname", "author-of-another-numbered-entry", "author-of-another-entry"],
)
def test_a_title_without_its_first_author_in_the_same_entry_is_not_cited(references: str) -> None:
    links = _match(references)
    assert (links.proven, links.open) == ((), ())


def test_a_year_at_the_line_end_right_before_the_title_is_no_border_of_two_entries() -> None:
    assert _pairs(_match(f"Brandt, C., Moser, D., 2015.\n{TITLE}. J. Flow 3.\n").proven) == [(CITING, CITED)]


def test_the_longest_of_titles_that_start_alike_wins_and_another_part_or_number_is_open() -> None:
    first, second = "2016_Brandt_part_one", "2017_Brandt_part_two"
    parts = (_work(first, f"{TITLE}. Part I", "Carl Brandt", 2016), _work(second, f"{TITLE}. Part II: Field tests", "Carl Brandt", 2017))
    links = _match(f"[1] Brandt, C.: {TITLE}. Part II: Field tests. J. Flow 5, 2017.\n", *parts)
    assert (_pairs(links.proven), links.open) == ([(CITING, second)], ())
    links = _match(f"[1] Brandt, C.: {TITLE}. Part III. J. Flow 6, 2018.\n", *parts)
    assert (links.proven, _pairs(links.open)) == ((), [(CITING, CITED)])
    numbered = [_work(f"201{number}_Brandt_part_{name}", f"{TITLE} {number}", "Carl Brandt", 2018) for number, name in ((2, "b"), (3, "c"))]
    links = _match(f"[1] Brandt, C.: {TITLE} 3. J. Flow 7, 2018.\n", *numbered)
    assert [(link.cited, link.quote.endswith(f"{TITLE} 3.")) for link in links.proven] == [("2013_Brandt_part_c", True)]
    links = _match(f"[1] Brandt, C.: {TITLE}: 2. Field tests. J. Flow 7, 2015.\n")
    assert (links.proven, _pairs(links.open)) == ((), [(CITING, CITED)])


def test_works_with_equal_titles_are_told_apart_by_the_year_of_the_entry_else_open() -> None:
    twin = _work("2018_Brandt_Estimating_the_drift", TITLE, "Carl Brandt", 2018)
    assert _pairs(_match(ENTRY, twin).proven) == [(CITING, CITED)]
    links = _match(ENTRY.replace("2015", "in press"), twin)
    assert (links.proven, _pairs(links.open)) == ((), [(CITING, CITED), (CITING, twin.key)])


def test_a_short_title_needs_its_year_in_the_entry_and_a_long_one_with_another_year_is_open() -> None:
    short = _work("2014_Brandt_Drift_maps", "Drift maps", "Carl Brandt", 2014)
    assert _pairs(_match("[1] Brandt, C.: Drift maps. Flow Press, 2014.\n", short).proven) == [(CITING, short.key)]
    links = _match("[1] Brandt, C.: Drift maps. Flow Press, 2011.\n[2] Keller, F.: Waves, 2014.\n", short)
    assert (links.proven, _pairs(links.open)) == ((), [(CITING, short.key)])
    links = _match(ENTRY.replace("2015", "2009"))
    assert (links.proven, _pairs(links.open)) == ((), [(CITING, CITED)])


def test_a_title_outside_the_references_is_not_cited_and_a_work_without_a_reference_heading_is_named() -> None:
    links = citations.match(_works(), {CITING: (ENTRY, "Text.\nReferences\n[1] Nobody.\n"), CITED: ("Text without a list.",)})
    assert (links.proven, links.open, links.headless) == ((), (), (CITED,))


def test_a_pair_with_a_stored_relation_of_another_role_in_the_same_direction_is_neither_proposed_nor_listed() -> None:
    works = _works()
    relation = schema.Relation.model_validate({"id": "r1", "role": "extends", "target": CITED, "detail": "d", "citing": UNVERIFIED})
    works[CITING] = works[CITING].model_copy(update={"relations": [relation]})
    links = citations.match(works, {CITING: (f"References\n{ENTRY}",)}, named={(CITING, CITED), (CITED, CITING)})
    assert (links.proven, links.open, links.openalex_only) == ((), (), ())
    assert _pairs(links.openalex_without_text) == [(CITED, CITING)]  # the other direction stays


def _citing(work: schema.Work, *relations: tuple[str, str, str]) -> schema.Work:
    """Return the work with relations r1, r2, ... of these roles, targets and locator statuses."""
    quoted = UNVERIFIED | {"quote": "q", "page": 1, "place": "Sec. 1"}
    built = [
        {"id": f"r{number}", "role": role, "target": target, "detail": f"d{number}", "citing": quoted | {"status": status}}
        for number, (role, target, status) in enumerate(relations, start=1)
    ]
    return work.model_copy(update={"relations": [schema.Relation.model_validate(item) for item in built]})


def test_a_stored_citation_without_a_confirmed_quote_is_proven_and_every_other_relation_stays() -> None:
    works, pages = _works(), {CITING: ("Survey of drifting markers", f"Text.\nReferences\n{ENTRY}")}
    for relations, proven in (
        ([("cites", CITED, "unverified")], ("r1",)),
        ([("cites", CITED, "needs_review"), ("cites", CITED, "no_text")], ("r1", "r2")),
        ([("cites", CITED, "verified"), ("cites", CITED, "unverified")], ("r2",)),
        ([("cites", CITED, "unverified"), ("uses", CITED, "unverified")], ("r1",)),
        ([("cites", CITED, "verified"), ("uses", CITED, "unverified")], ()),
    ):
        works[CITING] = _citing(works[CITING], *relations)
        links = citations.match(works, pages, named={(CITING, CITED)})
        assert (links.proven, links.open, links.openalex_only, links.stored_open) == ((), (), (), ())
        assert [(link.relations, link.page) for link in links.stored_proven] == ([(proven, 2)] if proven else [])


def test_a_stored_citation_the_pdf_does_not_prove_is_listed_with_its_reason() -> None:
    other = _work("2011_Ernst_Channel_flow", "Channel flow at low speed", "Eva Ernst", 2011)
    nameless = _work("2010_Nobody_Tide_tables", "Tide tables of the northern shore", "X", 2010)
    texts = {CITING: (f"References\n{ENTRY.replace('2015', '2009')}",), other.key: ("Text without a list.",)}
    works = _works(other, nameless)
    works[CITING] = _citing(works[CITING], *(("cites", key, "unverified") for key in (CITED, other.key, nameless.key)))
    works[CITED] = _citing(works[CITED], ("cites", other.key, "unverified"))
    works[other.key] = _citing(works[other.key], ("cites", CITED, "unverified"))
    links = citations.match(works, texts, named={(CITING, other.key)})
    assert (links.open, links.stored_proven, links.openalex_only) == ((), (), ())
    reasons = {(link.citing, link.cited): link.reason for link in links.stored_open}
    assert list(reasons) == sorted(reasons)
    assert "another year" in reasons[CITING, CITED]
    assert reasons[CITING, other.key] == "no entry with its title and first author; OpenAlex names the pair"
    assert "too short" in reasons[CITING, nameless.key]
    assert reasons[CITED, other.key] == "the citing work has no page texts"
    assert reasons[other.key, CITED] == "the citing work has no reference heading"
    assert [link.citing for link in citations.match(works, texts, [nameless.key]).stored_open] == [CITING]


def test_a_hit_whose_quote_the_check_does_not_confirm_is_open(monkeypatch: pytest.MonkeyPatch) -> None:
    refused = evidence.quotes.QuoteCheck("unverified", None, 0.0, "no match")
    monkeypatch.setattr(evidence.quotes, "verify_quote", lambda *_: refused)
    links = _match(ENTRY)
    assert (links.proven, [(link.cited, link.page) for link in links.open]) == ((), [(CITED, 2)])


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Return a project of five works, one excluded: Adler cites Brandt in its PDF, whose page texts lie in the cache beside the project."""
    mounts = tmp_path / "mounts"
    mounts.write_text("rootfs / ext4 rw 0 0\n", encoding="utf-8")
    monkeypatch.setattr(common.locks, "MOUNTS", mounts)
    folder, records = tmp_path / "project", tmp_path / "project" / "records"
    for path in (records / "taxonomy", records / "works", records / "resources", folder / "pdfs", tmp_path / "cache" / "pages"):
        path.mkdir(parents=True)
    weights = dict.fromkeys(("cites", "compares", "uses", "extends", "hierarchy", "block", "describes", "refers"), 1)
    settings = {"schema_version": 3, "name": "demo", "title": "Demo", "language": "de", "search_allowed": False, "edge_type_weights": weights}
    store.write_record(records / "project.yaml", schema.ProjectSettings.model_validate(settings))
    store.write_record(records / "exclusions.yaml", [schema.Exclusion(id="2012_Falk_Left_out", reason="off topic")])
    for name in ("guiding_questions", "topic_clusters", "method_groups", "building_blocks", "method_families", "aspects", "keywords"):
        (records / "taxonomy" / f"{name}.yaml").write_text("[]\n", encoding="utf-8")
    data = b"%PDF-1.4 invented"
    pages = ["Survey of drifting markers", f"Text.\nReferences\n{ENTRY}"]
    texts = evidence.text.PageTexts(hashlib.sha256(data).hexdigest(), tuple(pages), evidence.text.TEXT_LAYER, evidence.text._pages_sha256(pages))
    (tmp_path / "cache" / "pages" / f"{texts.sha256}.json").write_text(evidence.text._record(texts), encoding="utf-8")
    (folder / "pdfs" / f"{CITING}.pdf").write_bytes(data)
    for work in (
        _work(CITING, "Survey of drifting markers", "Ann Adler", 2022, openalex_id="W1", pdf={"name": f"{CITING}.pdf", "sha256": texts.sha256}),
        _work(CITED, TITLE, "Carl Brandt", 2015, openalex_id="W2"),
        _work("2011_Ernst_Channel_flow", "Channel flow at low speed", "Eva Ernst", 2011, openalex_id="W3"),
        _work("2012_Falk_Left_out", "Left out of the project", "Finn Falk", 2012, openalex_id="W4"),
        _work("2010_Gerber_Unknown_there", "Unknown there", "Gina Gerber", 2010, openalex_id="W5"),
    ):
        store.write_record(records / "works" / f"{work.key}.yaml", work)
    return folder


def _openalex(url: str) -> tuple[int, bytes]:
    """Answer the batch of the shown works: W1 names W2, W3, the excluded W4 and a foreign work, W2 names W3, W5 is not known."""
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    assert query["filter"] == ["openalex:W5|W3|W2|W1"]
    references = {"W1": ["W2", "W3", "W4", "W9"], "W2": ["W3"], "W3": None}
    results = [
        {"id": f"https://openalex.org/{key}", "referenced_works": cited and [f"https://openalex.org/{name}" for name in cited]}
        for key, cited in references.items()
    ]
    return 200, json.dumps({"results": results}).encode()


def _works_on_disk(project: Path) -> Mapping[str, bytes]:
    return {path.name: path.read_bytes() for path in (project / "records" / "works").iterdir()}


def test_a_run_sets_openalex_beside_the_pdf_and_writes_an_update_file_that_store_verifies(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    before, cache = _works_on_disk(project), project.parent / "cache"
    links = citations.propose(project, cache, [], env={}, transport=_openalex)
    assert cli.main(["cite-links", "--project", str(project), "--cache", str(cache)]) == 0  # answered from the cache of the run before
    printed = capsys.readouterr().out
    assert "proposed: 1\n" in printed
    assert f"store --project {project} --cache {cache} {project / citations.UPDATE_FILE}\n" in printed
    assert _pairs(links.proven) == [(CITING, CITED)]
    assert links.confirmed == 1
    assert _pairs(links.openalex_only) == [(CITING, "2011_Ernst_Channel_flow")]
    assert _pairs(links.openalex_without_text) == [(CITED, "2011_Ernst_Channel_flow")]
    assert links.notes == ("2010_Gerber_Unknown_there: not answered by OpenAlex",)
    assert _works_on_disk(project) == before  # nothing is stored
    report = (project / citations.REPORT_FILE).read_text(encoding="utf-8")
    assert f"- {CITING} → {CITED}, page 2\n" in report
    data: Any = yaml.safe_load((project / citations.UPDATE_FILE).read_text(encoding="utf-8"))
    (entry,) = data["works"]
    (relation,) = entry["add_relations"]
    assert (entry["key"], relation["role"], relation["detail"], relation["place"]) == (CITING, "cites", "Zitiert Brandt (2015).", "References")
    assert update.store_files(project, cache, [project / citations.UPDATE_FILE], env={}, transport=_openalex).statuses == {"verified": 1}


def test_a_run_writes_the_quote_of_a_stored_citation_which_store_files_with_its_id_and_detail_kept(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cache, path = project.parent / "cache", project / "records" / "works" / f"{CITING}.yaml"
    store.write_record(path, _citing(store.load_project(project).works[CITING], ("cites", CITED, "unverified")))
    before = _works_on_disk(project)
    citations.propose(project, cache, [], env={}, transport=_openalex)
    assert cli.main(["cite-links", "--project", str(project), "--cache", str(cache)]) == 0
    printed = capsys.readouterr().out
    assert "proposed: 0\n" in printed
    assert "stored citations proven: 1\n" in printed
    assert "literature-evidence-map store " in printed  # also without a new pair
    assert _works_on_disk(project) == before
    report = (project / citations.REPORT_FILE).read_text(encoding="utf-8")
    assert f"## Stored citations proven\n\n- {CITING} → {CITED}, page 2 (r1)\n" in report
    (entry,) = yaml.safe_load((project / citations.UPDATE_FILE).read_text(encoding="utf-8"))["works"]
    (change,) = entry.pop("update_relations")
    assert (entry, sorted(change)) == ({"key": CITING}, ["id", "page", "place", "quote"])
    assert update.store_files(project, cache, [project / citations.UPDATE_FILE], env={}, transport=_openalex).statuses == {"verified": 1}
    (relation,) = store.load_project(project).works[CITING].relations
    assert (relation.id, relation.detail, relation.citing.status, relation.citing.place) == ("r1", "d1", "verified", "References")
    links = citations.propose(project, cache, [], env={}, transport=_openalex)
    assert (links.proven, links.stored_proven, links.stored_open) == ((), (), ())  # a confirmed one is not matched again


def test_the_update_file_holds_the_new_and_the_stored_citations_of_a_work_in_one_entry() -> None:
    works = _works()
    links = citations.Links(
        proven=(citations.Link(CITING, CITED, 1, "q"), citations.Link(CITED, CITING, 1, "q")),
        open=(),
        stored_proven=(citations.Link(CITING, "other", 2, "p", relations=("r1", "r4")),),
    )
    entries = yaml.safe_load(citations.render_update(links, works, "en"))["works"]
    assert [(entry["key"], len(entry.get("add_relations", [])), len(entry.get("update_relations", []))) for entry in entries] == [
        (CITED, 1, 0),
        (CITING, 1, 2),
    ]


def test_keys_limit_the_pairs_to_those_with_one_of_them_and_an_unknown_or_excluded_key_is_refused(project: Path) -> None:
    cache = project.parent / "cache"
    links = citations.propose(project, cache, ["2011_Ernst_Channel_flow"], env={}, transport=_openalex)
    assert (links.proven, len(links.openalex_only), len(links.openalex_without_text)) == ((), 1, 1)
    with pytest.raises(ValueError, match="no shown work of the project: 2012_Falk_Left_out, nowhere"):
        citations.propose(project, cache, [CITED, "2012_Falk_Left_out", "nowhere"], env={}, transport=_openalex)


def test_an_answer_without_a_results_list_ends_the_run_before_anything_is_written(project: Path) -> None:
    with pytest.raises(http.SourceError, match="without a results list"):
        citations.propose(project, project.parent / "cache", [], env={}, transport=lambda _: (200, b"{}"))
    assert not (project / citations.UPDATE_FILE).exists()
