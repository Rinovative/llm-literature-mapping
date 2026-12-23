"""Search of a project in OpenAlex as a tool: query pages, or the references and citations of given works (REFERENCE.md section 3).

Responsibilities:
  - Run a query search (`run_queries`) under the project lock (`common.locks.hold_project`): the pages of each query by
    cursor, at most `pages_per_query`, every hit recorded in the candidate ledger with its route and query text and its
    rank across the pages of its query
  - Run a snowball (`run_snowball`) under the same lock from given works (work keys or OpenAlex ids; when none is given,
    every work with an OpenAlex id, in tier order), at most `parents_per_level` of them: their references in batches, at
    most `references_per_parent` each, and their citations by cursor, at most `citation_pages_per_parent` pages each,
    every hit recorded with its route and its parent
  - Record each hit in the ledger (`project_candidates.record`), the hits of a page before the next page is requested,
    also one a work holds or the owner excluded, and count it as `held` or `excluded`; write the short report
    `records/reports/search-<run>.md` (`render_report`) with the counts, the hits not recorded for their DOI and the
    notes, and the ranked candidates for the operating agent to read (`sources_rank.write_report`)
  - Build the candidate of an OpenAlex work object (`openalex_candidate`), the one builder, which the fetch's lookup of
    a work without candidate shares: cleaned title and author names, normalised DOI, rebuilt abstract and every
    location, the best open-access one first
  - Build the request client of a run (`run_client`): the cache folder `<cache>/<run>`, which like `<cache>` itself lies
    outside every project folder; and remove that folder for the command once the run ended (`remove_run_cache`)

Design principles:
  - A tool, not a procedure: no plan file, no chain between runs, no screening prerequisite, no pinned result; the
    operating agent chooses the order, and the user decides it with the agent
  - Repeatable: the ledger takes a discovery once, so a rerun of a run id on its cache answers records nothing new, and a
    run a failed request ended resumes by that rerun; the report states the candidates this run id found first
  - OpenAlex only, through the caller's `sources_http.JsonClient`; every request value comes from a query checked here,
    an OpenAlex id or a cursor the API returned, so no personal data enters a request; whether an answer comes from the
    cache or the network is the choice of the client's cache folder (a run's own folder replays it, a new one captures)
  - Every hit is recorded, also one seen before through another route; a hit without a `W…` id or a title, or whose
    candidate the schema refuses (a DOI of an unknown form), is counted `unusable` and not recorded
  - A field the answer lacks or holds in another type is empty, never guessed; an abstract is rebuilt only from an
    inverted index whose positions are exactly 0 to n-1, each once, with n at least 1

This module does NOT:
  - Screen, fetch or import candidates, use another source than OpenAlex, refresh a cached answer it accepted, or draft
    the queries (the operating agent does)

Notes:
  Requests (all `GET https://api.openalex.org`):
    query `/works?search=…&per_page=100&select=…&cursor=…` (`*`, then `meta.next_cursor`); parents
    `/works?filter=openalex:W1|W2|…&per_page=50&select=id,referenced_works` in batches of 50; then per parent in order its
    references `/works?filter=openalex:W1|W2|…&per_page=50&select=…`, the first `references_per_parent` of its
    `referenced_works` in batches of 50, and its citations `/works?filter=cites:<W id>&sort=cited_by_count:desc&per_page=100&
    select=…&cursor=…`. A list answer without a results list (a 404 included) ends the run with `sources_http.SourceError`,
    and the client forgets the answer (`sources_http.JsonClient.forget`), so a rerun sends that request again. A work a
    reference or parent lookup answers that its batch did not ask for is counted as `unrequested`: it is no reference of
    the parent and not recorded. A citation row is recorded only when its own `referenced_works` is a list that holds the
    parent; any other row is counted as `citation_unconfirmed` and not recorded.
  Status of a hit (`Hit.status`, once per candidate and run, by its first hit):
    `conflict` (the ledger refused the DOI, nothing written), `held` (a work holds the candidate as the ledger records
    it, with the DOI it keeps), `excluded` (the owner excluded it), else `new` when the candidate's first discovery is
    of this run id and `seen` when it was found before.

"""

import contextlib
import re
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal

from pydantic import ValidationError

from literature_evidence_map import common
from literature_evidence_map.project import project_candidates as candidates
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store

from . import sources_http as http
from . import sources_openalex as openalex
from . import sources_rank as ranking
from . import sources_typography as typography

SELECT = "id,doi,display_name,authorships,publication_year,type,abstract_inverted_index,referenced_works,best_oa_location,locations"
PARENT_SELECT = "id,referenced_works"
MAX_QUERY_CHARS = 200
_QUERY_REFUSED = "&=?#\\"  # URL syntax a query must not carry into a request
_PAGE = 100  # results per query or citation page
_BATCH = 50  # ids per parent or reference batch
_HELD = "another writer of the project runs"
_ANSWER = re.compile(r"[0-9a-f]{64}\.json")  # the name of a cached answer (`sources_http.JsonClient`)

type Status = Literal["new", "seen", "held", "excluded", "conflict"]


@dataclass(frozen=True, slots=True)
class Hit:
    """A candidate a run found: the candidate as the first hit read it, its status, the work that holds it and how it was found."""

    candidate: schema.Candidate
    status: Status
    holder: str | None
    how: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Result:
    """The outcome of a run: one hit per candidate in the order found, the hits not recorded, the notes of cuts and the report file."""

    run: str
    hits: tuple[Hit, ...]
    skipped: Mapping[str, int]  # `unusable`, `unrequested` and `citation_unconfirmed`, each when above 0
    notes: tuple[str, ...]
    path: Path

    def counts(self) -> dict[str, int]:
        """Return the hits per status and the skipped ones, each name once, sorted."""
        counts: Counter[str] = Counter(hit.status for hit in self.hits)
        return dict(sorted({**counts, **self.skipped}.items()))


def _check_run(run: str) -> None:
    """Refuse a run id that does not match `schema.SEARCH_RUN_PATTERN`."""
    if not re.fullmatch(schema.SEARCH_RUN_PATTERN, run):
        msg = f"run id {run!r} does not match {schema.SEARCH_RUN_PATTERN}"
        raise ValueError(msg)


def _check_query(query: str) -> str:
    """Return the query stripped, refusing one outside 1 to `MAX_QUERY_CHARS` characters, of more than one line or with URL syntax."""
    text = query.strip()
    if not 1 <= len(text) <= MAX_QUERY_CHARS or len(text.splitlines()) != 1 or any(char in text for char in _QUERY_REFUSED):
        msg = f"query {query!r}: a query holds 1 to {MAX_QUERY_CHARS} characters after stripping on one line, none of {' '.join(_QUERY_REFUSED)}"
        raise ValueError(msg)
    return text


def _text(value: object) -> str | None:
    """Return a string value, None for anything else."""
    return value if isinstance(value, str) else None


def _abstract(index: object) -> str | None:
    """Return the abstract of an inverted index, each word at each of its positions; None unless they are exactly 0 to n-1, n > 0."""
    if not isinstance(index, dict):
        return None
    words: dict[int, str] = {}
    for word, places in index.items():
        if not isinstance(places, list):
            return None
        for place in places:
            if not isinstance(place, int) or isinstance(place, bool) or place in words:
                return None
            words[place] = word
    if not words or sorted(words) != list(range(len(words))):
        return None
    return " ".join(words[place] for place in range(len(words)))


def _location(data: object) -> schema.OaLocation | None:
    """Return the location of an OpenAlex location object, None for one without a boolean `is_oa`."""
    if not isinstance(data, dict) or not isinstance(is_oa := data.get("is_oa"), bool):
        return None
    return schema.OaLocation(
        pdf_url=_text(data.get("pdf_url")),
        landing_url=_text(data.get("landing_page_url")),
        is_oa=is_oa,
        version=_text(data.get("version")),
        license=_text(data.get("license")),
    )


def openalex_candidate(data: Mapping[str, Any], discovery: schema.Discovery) -> schema.Candidate | None:
    """Return the candidate of an OpenAlex work object with its one discovery, or None for an unusable one (module principles).

    The one builder of a candidate from an OpenAlex answer of the `SELECT` fields, for the search's hits and the fetch's
    lookup (`sources_fetch`) alike: its locations are the answer's `best_oa_location` first, then each other of its
    `locations` in their order.
    """
    work_id = openalex.short_id(data.get("id"))
    title = typography.clean_title(name) if (name := _text(data.get("display_name"))) else ""
    if work_id is None or not title:
        return None
    authorships = data.get("authorships")
    authors = [
        cleaned
        for authorship in (authorships if isinstance(authorships, list) else [])
        if isinstance(authorship, dict) and isinstance(author := authorship.get("author"), dict) and (name := _text(author.get("display_name")))
        if (cleaned := typography.clean_name(name))
    ]
    best, others = data.get("best_oa_location"), data.get("locations")
    raw = ([best] if isinstance(best, dict) else []) + [item for item in (others if isinstance(others, list) else []) if item != best]
    year, doi = data.get("publication_year"), _text(data.get("doi"))
    try:
        return schema.Candidate(
            id=work_id,
            doi=schema.normalize_doi(doi) if doi and doi.strip() else None,
            title=title,
            authors=authors,
            year=year if isinstance(year, int) and not isinstance(year, bool) else None,
            type=_text(data.get("type")),
            abstract=_abstract(data.get("abstract_inverted_index")),
            locations=[location for item in raw if (location := _location(item))],
            discoveries=[discovery],
        )
    except ValidationError:
        return None


def _references(data: Mapping[str, Any]) -> tuple[str, ...]:
    """Return the short ids of a work's `referenced_works` in their order, each once; other forms are skipped."""
    references = data.get("referenced_works")
    return tuple(dict.fromkeys(short for item in (references if isinstance(references, list) else []) if (short := openalex.short_id(item))))


def _how(found: schema.Discovery) -> str:
    """Return the words for how a discovery found a candidate."""
    if found.route == "query":
        return f"query «{found.query}», rank {found.rank}"
    return f"{'reference of' if found.route == 'reference' else 'cites'} {found.parent}"


@dataclass
class _Run:
    """The state of a search run while it holds the project lock: the ledger it passes on and what the run found so far."""

    folder: Path
    run: str
    settings: schema.SearchSettings
    tiers: Sequence[schema.Tier]
    client: http.JsonClient
    works: Mapping[str, schema.Work]
    ledger: candidates.Ledger
    excluded: frozenset[str]
    found: dict[str, Hit] = field(default_factory=dict)
    skipped: Counter[str] = field(default_factory=Counter)
    notes: list[str] = field(default_factory=list)
    holders: candidates.Holders = field(init=False)

    def __post_init__(self) -> None:
        """Index the works, which no search changes."""
        self.holders = candidates.holders(self.works)

    def page(self, params: Mapping[str, str]) -> tuple[list[object], object]:
        """Return the results of a `/works` list request and its `meta.next_cursor` (None when absent).

        A list answer without a results list raises `http.SourceError`, and the client forgets the answer, so a rerun
        sends the request again.
        """
        data = self.client.get(openalex.HOST, "/works", params) or {}
        results = data.get("results")
        if not isinstance(results, list):
            self.client.forget(openalex.HOST, "/works", params)
            msg = f"{http.request_url(openalex.HOST, '/works', params)}: OpenAlex answered without a results list"
            raise http.SourceError(msg)
        meta = data.get("meta")
        return results, meta.get("next_cursor") if isinstance(meta, dict) else None

    def paged(self, params: Mapping[str, str], pages: int, label: str) -> Iterator[object]:
        """Yield the results of at most `pages` cursor pages in order, the next page requested once the caller took the page before.

        A list that has more after them is noted as cut.
        """
        cursor: object = "*"
        for _ in range(pages):
            results, cursor = self.page({**params, "cursor": str(cursor)})
            yield from results
            if not results or not isinstance(cursor, str):
                return
        if pages:
            self.notes.append(f"{label}: further pages after the first {pages} not read")

    def status(self, outcome: candidates.Outcome, candidate_id: str, holder: str | None) -> Status:
        """Return the status of a candidate's first hit of the run (module Notes: Status of a hit)."""
        if outcome == "conflict":
            return "conflict"
        if holder is not None:
            return "held"
        if candidate_id in self.excluded:
            return "excluded"
        return "new" if self.ledger.candidates[candidate_id].discoveries[0].run == self.run else "seen"

    def hit(self, data: object, discovery: schema.Discovery) -> None:
        """Record a hit with its discovery, or count it unusable; the first hit of a candidate fixes its status, later ones add how."""
        if not isinstance(data, dict) or (candidate := openalex_candidate(data, discovery)) is None:
            self.skipped["unusable"] += 1
            return
        outcome, self.ledger = candidates.record(self.folder, self.ledger, candidate)
        how = _how(discovery)
        if (known := self.found.get(candidate.id)) is not None:
            self.found[candidate.id] = replace(known, how=(*known.how, how))
            return
        holder = self.holders.of(self.ledger.candidates.get(candidate.id, candidate))  # as recorded, with the DOI it keeps
        self.found[candidate.id] = Hit(candidate, self.status(outcome, candidate.id, holder), holder, (how,))

    def query(self, text: str) -> None:
        """Read the pages of a query, recording each page's hits, ranked across the pages, before the next page."""
        params = {"search": text, "per_page": str(_PAGE), "select": SELECT}
        for rank, item in enumerate(self.paged(params, self.settings.pages_per_query, f"query «{text}»"), start=1):
            self.hit(item, schema.Discovery(run=self.run, route="query", query=text, rank=rank))

    def requested(self, results: list[object], batch: Sequence[str]) -> Iterator[object]:
        """Yield the results of a lookup by id that its batch asked for, counting each other work `unrequested` (module Notes: Requests)."""
        for item in results:
            if isinstance(item, dict) and openalex.short_id(item.get("id")) not in batch:
                self.skipped["unrequested"] += 1
            else:
                yield item

    def _parent(self, name: str) -> str | None:
        """Return the OpenAlex id a name stands for: itself, or that of the work it keys; None for any other name."""
        if re.fullmatch(schema.OPENALEX_ID_PATTERN, name):
            return name
        work = self.works.get(name)
        return work.metadata.openalex_id if work is not None else None

    def _works_in_order(self) -> dict[str, str]:
        """Return the group of each work with an OpenAlex id by that id, ordered by tier, core works first where no tier decides, then by key."""
        order = {tier.key: index for index, tier in enumerate(self.tiers)}

        def place(work: schema.Work) -> tuple[int, bool, str]:
            return order.get(work.classification.tier or "", len(order)), not work.classification.core, work.key

        groups: dict[str, str] = {}
        for work in sorted(self.works.values(), key=place):
            if (parent := work.metadata.openalex_id) is not None:
                kind = work.classification
                groups.setdefault(parent, f"tier {kind.tier}" if kind.tier in order else "core" if kind.core else "not core")
        return groups

    def parents(self, names: Sequence[str]) -> list[str]:
        """Return the OpenAlex ids of the parents named by OpenAlex id or work key, cut to `parents_per_level`.

        Without names they are every work with an id (`_works_in_order`), and the note of the cut counts the works left
        out per tier, or per core and other works where no tier decides.

        Raises
        ------
        ValueError
            If a name is neither an OpenAlex id nor the key of a work with an OpenAlex id, listing every such name, or no
            parent is left.

        """
        groups = {} if names else self._works_in_order()
        ids = [self._parent(name) for name in names] if names else list(groups)
        if unknown := [name for name, parent in zip(names, ids, strict=False) if parent is None]:
            msg = f"neither an OpenAlex id nor the key of a work with an OpenAlex id: {', '.join(unknown)}"
            raise ValueError(msg)
        parents = list(dict.fromkeys(parent for parent in ids if parent is not None))
        if not parents:
            msg = "no work with an OpenAlex id to snowball from"
            raise ValueError(msg)
        limit = self.settings.parents_per_level
        if len(parents) > limit:
            left = Counter(groups[parent] for parent in parents[limit:] if parent in groups)
            which = f" ({', '.join(f'{group}: {count}' for group, count in left.items())})" if left else ""
            self.notes.append(f"parent works not read (beyond parents_per_level {limit}): {len(parents) - limit}{which}")
        return parents[:limit]

    def expand(self, parent: str, references: tuple[str, ...]) -> None:
        """Record the references, then the citations of a parent (module Notes: Requests)."""
        limit = self.settings.references_per_parent
        if len(references) > limit:
            self.notes.append(f"{parent}: references not read (beyond references_per_parent {limit}): {len(references) - limit}")
        references = references[:limit]
        for start in range(0, len(references), _BATCH):
            batch = references[start : start + _BATCH]
            results, _ = self.page({"filter": "openalex:" + "|".join(batch), "per_page": str(_BATCH), "select": SELECT})
            for item in self.requested(results, batch):  # a work the batch did not ask for is no reference of the parent
                self.hit(item, schema.Discovery(run=self.run, route="reference", parent=parent))
        params = {"filter": f"cites:{parent}", "sort": "cited_by_count:desc", "per_page": str(_PAGE), "select": SELECT}
        for item in self.paged(params, self.settings.citation_pages_per_parent, f"{parent}: citations"):
            if isinstance(item, dict) and parent in _references(item):
                self.hit(item, schema.Discovery(run=self.run, route="citation", parent=parent))
            else:  # a row whose own `referenced_works` does not list the parent: counted, not recorded, and the run goes on
                self.skipped["citation_unconfirmed"] += 1

    def snowball(self, parents: Sequence[str]) -> None:
        """Read the parents' references in batches, then expand each parent in order (module Notes: Requests)."""
        references: dict[str, tuple[str, ...]] = {}
        for start in range(0, len(parents), _BATCH):
            batch = parents[start : start + _BATCH]
            results, _ = self.page({"filter": "openalex:" + "|".join(batch), "per_page": str(_BATCH), "select": PARENT_SELECT})
            answered = self.requested(results, batch)  # only its own batch's parents: no answer replaces another batch's references
            references |= {short: _references(item) for item in answered if isinstance(item, dict) and (short := openalex.short_id(item.get("id")))}
        for parent in parents:
            if parent not in references:
                self.notes.append(f"{parent}: not delivered by OpenAlex, no references read")
            self.expand(parent, references.get(parent, ()))

    def finish(self) -> Result:
        """Write the report of the run and return its result."""
        path = self.folder / common.paths.REPORTS / f"search-{self.run}.md"
        result = Result(self.run, tuple(self.found.values()), dict(self.skipped), tuple(self.notes), path)
        common.files.ensure_folders(path.parent)
        common.files.replace_text(path, render_report(result), temporary=self.folder / common.paths.SLOT)
        return result


def _line(hit: Hit) -> str:
    """Return the report line of a hit: id, title, year and how it was found."""
    year = hit.candidate.year if hit.candidate.year is not None else "no year"
    return f"- {hit.candidate.id} «{hit.candidate.title}» ({year}): {'; '.join(hit.how)}"


def render_report(result: Result) -> str:
    """Return the Markdown of the report of a run in English: the counts, the hits only this report names (DOI conflicts) and the notes."""
    names = {
        "new": "new candidates",
        "seen": "candidates seen before",
        "held": "held by a work",
        "excluded": "excluded",
        "conflict": "DOI conflict, not recorded",
        "unusable": "unusable",
        "unrequested": "not requested",
        "citation_unconfirmed": "citation unconfirmed",
    }
    lines = [f"# Search {result.run}", "", "| Outcome | Hits |", "| --- | ---: |"]
    lines += [f"| {names[name]} | {count} |" for name, count in result.counts().items()]
    if conflicts := [_line(hit) for hit in result.hits if hit.status == "conflict"]:
        lines += ["", "## Not recorded: another candidate holds the DOI, or the candidate has another one", "", *conflicts]
    if result.notes:
        lines += ["", "## Notes", "", *(f"- {note}" for note in result.notes)]
    return "\n".join([*lines, ""])


def run_client(cache: Path, run: str, env: Mapping[str, str]) -> http.JsonClient:
    """Return the request client of a run, its cache folder `<cache>/<run>` created when missing and synced (`common.files.ensure_folders`).

    `env` may hold `OPENALEX_API_KEY`.

    Raises
    ------
    ValueError
        If the run id does not match `schema.SEARCH_RUN_PATTERN`.
    FileNotFoundError
        If the cache folder is missing.
    common.locks.LockError
        If the cache folder itself, `<cache>/<run>` or a host folder in it lies inside any project folder (the latter two
        by `sources_http.JsonClient`), before anything is created; `<cache>/<run>` resolving outside does not exempt it.

    """
    _check_run(run)
    if not cache.is_dir():
        msg = f"cache folder {cache} does not exist"
        raise FileNotFoundError(msg)
    common.locks.require_outside(cache)  # the supplied folder too: its run-named child may link out of the project it lies in
    client = http.JsonClient(cache / run, api_key=env.get(http.KEY_VARIABLE) or None)  # refuses a folder of it inside a project
    common.files.ensure_folders(cache / run)  # in the existing cache folder, synced up to its mount
    return client


def remove_run_cache(cache: Path, run: str) -> bool:
    """Delete the cache folder `<cache>/<run>` of an ended run and return whether it is gone; one that holds anything but cached answers stays whole.

    Raises
    ------
    ValueError
        If the run id does not match `schema.SEARCH_RUN_PATTERN`, so the folder is never `<cache>` itself.

    """
    _check_run(run)
    folder = cache / run
    with contextlib.suppress(OSError):  # the run has ended well: a folder that cannot be deleted stays
        hosts = [folder, *folder.iterdir()]
        answers = [path for host in hosts[1:] if host.name in http.HOSTS for path in host.iterdir()]
        links = any(path.is_symlink() for path in (*hosts, *answers))
        if links or any(host.name not in http.HOSTS for host in hosts[1:]) or not all(_ANSWER.fullmatch(path.name) for path in answers):
            return False
        for path in answers:
            path.unlink()
        for path in reversed(hosts):  # only empty folders: an entry that appeared meanwhile stays
            path.rmdir()
        return True
    return False


def _execute(folder: Path, run: str, client: http.JsonClient, search: Callable[[_Run], None]) -> Result:
    """Load the project and its ledger under the project lock, run the search on them, write both reports and return the result.

    Raises
    ------
    ValueError
        If the run id is malformed, the project does not allow search or does not load, the ledger does not load, or the
        search refuses its input.
    common.locks.LockError
        If the project lock is held (`common.locks.hold_project`) or the folder lies on no local file system.
    http.SourceError
        If a request fails or a list answer has no results list; the hits recorded before stay in the ledger, and a rerun
        of the run id continues from the cache.

    """
    _check_run(run)
    common.locks.require_local(folder)
    with common.locks.hold_project(folder, _HELD):
        project = store.load_project(folder)
        if not project.settings.search_allowed:
            msg = f"project {folder} does not allow search (search_allowed: false)"
            raise ValueError(msg)
        ledger = candidates.load(folder, project.exclusions)
        excluded = frozenset(exclusion.id for exclusion in project.exclusions)
        state = _Run(folder, run, project.settings.search, project.settings.tiers, client, project.works, ledger, excluded)
        search(state)
        result = state.finish()  # first: it alone names the DOI conflicts
        ranking.write_report(folder, project, state.ledger)
        return result


def run_queries(folder: Path, run: str, queries: Sequence[str], client: http.JsonClient) -> Result:
    """Run the queries on OpenAlex and return the result (module Responsibilities).

    Parameters
    ----------
    folder : Path
        Project folder; it must lie on a local file system.
    run : str
        Run id (`schema.SEARCH_RUN_PATTERN`), every discovery's run and the name of the report `records/reports/search-<run>.md`.
    queries : Sequence[str]
        The queries; each is stripped and must hold 1 to `MAX_QUERY_CHARS` characters on one line without URL syntax.
    client : http.JsonClient
        The request client; its cache folder decides between replay and a fresh capture.

    Raises
    ------
    ValueError
        If a query is refused (before the lock is taken), or as `_execute` lists.
    common.locks.LockError, http.SourceError
        As `_execute`.

    """
    texts = [_check_query(query) for query in queries]

    def search(state: _Run) -> None:
        for text in texts:
            state.query(text)

    return _execute(folder, run, client, search)


def run_snowball(folder: Path, run: str, names: Sequence[str], client: http.JsonClient) -> Result:
    """Read the references and citations of the named works on OpenAlex and return the result (module Responsibilities).

    Parameters
    ----------
    folder : Path
        Project folder; it must lie on a local file system.
    run : str
        Run id, as for `run_queries`.
    names : Sequence[str]
        The parents by work key or OpenAlex id; every work with an OpenAlex id, in tier order, when empty.
    client : http.JsonClient
        The request client; its cache folder decides between replay and a fresh capture.

    Raises
    ------
    ValueError
        If a name names no parent or no parent is left, before the first request, or as `_execute` lists.
    common.locks.LockError, http.SourceError
        As `_execute`.

    """

    def search(state: _Run) -> None:
        state.snowball(state.parents(names))

    return _execute(folder, run, client, search)
