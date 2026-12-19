"""Search of a project in OpenAlex in rounds: a query run, then snowball rounds from screened includes (docs/PLAN.md 4.3).

Responsibilities:
  - Load a search plan and check it against the project's guiding questions (`load_plan`): one or two queries per
    question, no query of an unknown question, no two queries equal after casefolding and collapsing whitespace; one
    error lists every violation
  - Run a query run (`run_search`) under the project lock (`common.locks.hold_project`, refused while a review apply is
    pending recovery): the seeds by OpenAlex id or DOI and the query pages by cursor, all at level 0
  - Run a snowball round (`run_round`) under the same lock after an applied screening: pin its predecessor (the search
    run that screening scoped), the screening's apply evidence, the criteria digest, the current includes and the
    parents before the first request, then read the parents' references (in batches) and citations (by cursor) at the
    predecessor's level plus one
  - Record every hit in the candidate ledger with its route (`project_candidates.record`), the hits of a page before the
    next page is requested, and keep the run's record in `candidates/runs/<run>/`, each folder of that path synced into
    its parent first, existing ones too: a query run's `plan.yaml` before the first request, `run.yaml` with status
    `running` then and again with each request before a hit of its answer is recorded, at the end `complete` with the
    result digest (`result_sha256` of `run_discoveries`) or `stopped` with the reason of the `sources_http.SourceError`
    that ended it (re-raised once the record is written); an existing `run.yaml` pins its run (Notes: Replay)
  - Give `sources_recall` and the screening the search's own checks of a chain: a run's record (`load_run`), its result
    digest against the ledger (`check_result`), a round's link to its pinned predecessor record (`pinned_predecessor`),
    the walk over both from a run back to its query run (`check_chain`) and a round's pinned includes and parents
    against the ledger (`unpinned`)
  - Build the request client of a run (`run_client`): the cache folder `<cache>/<run>`, which like `<cache>` itself lies
    outside every project folder

Design principles:
  - Deterministic: the same plan or pins, settings and cached answers give the same requests in the same order and the
    same result digest, so a repeat or an offline replay of a run reproduces it; a repeat of a complete run writes
    nothing
  - A run keeps its plan or pins, settings and answers: a run id whose stored plan, pins or recorded settings differ is
    refused, and so is a run that does not reproduce the requests its record pins, so a run record always belongs to its
    plan or round and is never replaced by another run
  - Rounds, not an in-run traversal: a query run expands nothing, a seed included; only a screened `include` becomes a
    parent, each parent once per project, so screening decides what the snowball grows from
  - OpenAlex only, through the caller's `sources_http.JsonClient`; every request value comes from the plan, an OpenAlex
    id or a cursor the API returned, so no personal data enters a request; whether an answer comes from the cache or the
    network is the choice of the client's cache folder (a run's own folder replays it, a new one captures fresh)
  - Every hit is recorded, also one seen before through another route; a hit without a `W…` id or a title, or whose
    candidate the schema refuses (a DOI of an unknown form), is counted `unusable` and not recorded
  - A field the answer lacks or holds in another type is empty, never guessed; an abstract is rebuilt only from an
    inverted index whose positions are exactly 0 to n-1, each once, with n at least 1

This module does NOT:
  - Screen, fetch or import candidates, use another source than OpenAlex, refresh a cached answer it accepted, or draft
    the queries (the operating agent does); it reads a screening run's published files but imports nothing of
    `llm_literature_mapping.review`, which imports this package

Notes:
  Rounds:
    a query run records level 0: the seeds (route `seed`) and the query hits (route `query`, rank = 1-based position
    across the pages of its query). A snowball round is a run of its own, started after the screening of its
    predecessor's hits was applied; its level is the predecessor's plus one, at most `depth`. Its predecessor is the
    search run that screening scoped (`screening.search_run`), which must be a complete search run of the project that
    no round follows yet and whose record still holds the result digest that screening pinned
    (`screening.search_result_sha256`); another unfinished round, a screening another round used, a screening without
    `search_run` (screen again with `--search-run`), a scoped run without complete record or followed by a round, one
    whose record holds another result (the run captured again under its id since: screen it again with
    `--search-run`), a predecessor round without parents, a predecessor whose chain back to its query run does not hold
    (`check_chain`: a run whose result digest the ledger's discoveries of that run no longer give, or a record below it
    missing or other than the one its round pinned) and a screening criteria digest other than the current one refuse
    a new round; a repeat or resume checks the screening by its pinned digests, which cover its `search_run` and its
    result digest. Parents are the candidates whose latest decision under the current criteria digest is `include`,
    without owner exclusions, candidates a work holds (`project_candidates.held`) and parents of an earlier round, in
    OpenAlex id order (by number), at most `parents_per_level`; the rest is the overflow. An empty parent set completes
    the round with no request and ends the chain.
  Screening evidence (written by `llm_literature_mapping/review`, read here as plain files of the screening run folder):
    `run.yaml` (`review_model.RunPlan`, written by `review_run._settle`) with `items` `screening`,
    `screening.criteria_sha256` the current criteria digest, `screening.search_run` the scoped search run (absent for
    an unscoped screening, which starts no round) and `screening.search_result_sha256` that run's result digest at the
    screening's first start; `apply.journal.json` (written by `review_apply._stage`)
    with `screening` true, `run` the folder's name, `project` the project's real path, `report.sha256` the sha256 of
    the published `apply_report.md` (written by `review_apply._complete` after every replacement) and the list `files`,
    whose entries name a staged payload `staged` (the candidate with the decision the apply appended) and its sha256
    `new`. A new round requires each payload to have that sha256 and its candidate to hold that decision still (by
    `decision_sha256`, later decisions may follow it), so a candidate file restored to its copy before the apply refuses
    the round. A pending crash marker refuses through the project lock. A successful apply with no decision counts.
  Requests (all `GET https://api.openalex.org`):
    query `/works?search=…&per_page=100&select=…&cursor=…` (`*`, then `meta.next_cursor`), at most `pages_per_query`
    pages; seed `/works/<W id>` or `/works/doi:<doi>` (a 404 is an unresolved seed, and so is an answer that is not the
    requested work: another short id, or a DOI other than the seed after `project_schema.normalize_doi`, counted as
    `unrequested` and not recorded, so a merged id answered under its canonical one is listed, never a stop); parents
    `/works?filter=openalex:W1|W2|…&per_page=50&select=id,referenced_works` in batches of 50; then per parent in order its references
    `/works?filter=openalex:W1|W2|…&per_page=50&select=…`, the first `references_per_parent` of its `referenced_works`
    in batches of 50, and its citations `/works?filter=cites:<W id>&sort=cited_by_count:desc&per_page=100&select=…&
    cursor=…`, at most `citation_pages_per_parent` pages. A list answer without a results list (a 404 included) ends
    the run with `sources_http.SourceError` before the record holds the request, and the client forgets the answer
    (`sources_http.JsonClient.forget`), so a resume sends that request again. A work a reference or parent lookup
    answers that its batch did not ask for is counted as `unrequested`: it is no reference of the parent and not
    recorded, and no parent of another batch takes its references from it. A citation row is recorded only when its own
    `referenced_works` is a list that holds the parent; any other row (another list, none, or no list) is counted as
    `citation_unconfirmed` and not recorded, and the round goes on.
  Run record (`project_schema.SearchRun`):
    `requests` holds kind, URL without the key (`sources_http.request_url`) and the sha256 of the answer's canonical JSON
    (sorted keys, no spaces, UTF-8; None for a 404); `counts` the outcomes of `record`, `unusable`, `unrequested` and
    `citation_unconfirmed` (Requests) and the hits per route and level (`<route> level <n>`, unusable ones included, the
    rows counted under those two not); `snowball` a round's pins
    (`project_schema.SnowballRound`), written before its first request; `truncated` one line per cut; `result_sha256`
    the sha256 of the canonical JSON of the sorted distinct pairs [candidate id, discovery] of the ledger's discoveries
    tagged with the run (`run_discoveries`, the set `sources_recall` hashes too), each of which must be a usable hit of
    the call that completes the run: another one (left by an earlier run of the same id or by other code) refuses the
    completion and leaves the record as it is; `known_work`, `conflict` and unusable hits are only counted.
  Replay (an existing `run.yaml` pins its run):
    without one, a run id whose discoveries the ledger holds already is refused before anything is written or
    requested, as its record is lost (restore it, or use a new run id). With one, its `run` must be the run id of its
    folder, its `settings` the project's `search` settings, and a query run's
    `plan_sha256` the plan's digest, its `plan.yaml` still in place (only a new run, without a record, writes one); a
    round's pinned screening must be the one given, whose `run.yaml` and journal still have the pinned digests, the
    record in its predecessor's folder must still be the pinned one by the sha256 of its bytes, that run's, at the
    level before the round's (0 for a query run), with the pinned result digest, which the ledger's discoveries of that
    run must still give (`pinned_predecessor`), each link below it back to the query run likewise (`check_chain`), and
    the ledger must still hold each pinned include as that decision
    (`decision_sha256`) with every parent a pinned include (`unpinned`); all checked before anything is written or
    requested. A round then uses its pinned parents whatever was decided or excluded since. Next every stored request
    is requested again by its URL and must give its answer digest, before anything is written; then the i-th request
    must equal its i-th request (kind, URL, answer digest) as far as its list reaches, and a complete record allows none
    beyond; a difference, also of a damaged cache entry, raises `ValueError`. Until
    the run has reproduced the stored requests it writes no `run.yaml`, a failed request re-raises without writing and
    an end there is refused; a stopped or running record is then resumed: the hits of its recorded answers are recorded
    again (a hit recorded before changes nothing), and a crash after a request's checkpoint is replayed so. A repeat of
    a complete record writes nothing, neither ledger nor record: its result digest is again that of the ledger's
    discoveries of the run, each of which must be a hit it reproduced; it compares its own record with the stored one,
    all but the counts (it records no outcome), and returns the stored one.

"""

import hashlib
import json
import re
import urllib.parse
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import ValidationError

from llm_literature_mapping import common
from llm_literature_mapping.project import project_candidates as candidates
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store

from . import sources_http as http
from . import sources_openalex as openalex
from . import sources_typography as typography

SELECT = "id,doi,display_name,authorships,publication_year,type,abstract_inverted_index,referenced_works,best_oa_location,locations"
PARENT_SELECT = "id,referenced_works"
PLAN_FILE = "plan.yaml"
RUN_FILE = "run.yaml"
SCREENING_FILES = ("run.yaml", "apply.journal.json", "apply_report.md")  # a screening run's plan, apply journal and published report
MAX_QUERIES_PER_QUESTION = 2
_PAGE = 100  # results per query or citation page
_BATCH = 50  # ids per parent or reference batch
_HELD = "another writer of the project runs"

type _Kind = Literal["query", "seed", "parents", "references", "citations"]  # the kinds of `project_schema.RunRequest`


def _sha256(data: object) -> str:
    """Return the sha256 of the canonical JSON of the data (sorted keys, no spaces, UTF-8)."""
    return hashlib.sha256(_canonical(data).encode("utf-8")).hexdigest()


def _canonical(data: object) -> str:
    """Return the canonical JSON of the data: sorted keys, no spaces, characters unescaped."""
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def decision_sha256(decision: schema.Decision) -> str:
    """Return the identity of a screening decision a round pins: the sha256 of its canonical JSON."""
    return _sha256(decision.model_dump(mode="json"))


def result_sha256(pairs: Iterable[tuple[str, schema.Discovery]]) -> str:
    """Return the result digest of a run's pairs of candidate id and discovery: the sha256 of the distinct pairs, sorted (module Notes)."""
    distinct = sorted({(hit, _canonical(found.model_dump(mode="json"))) for hit, found in pairs})
    return _sha256([[hit, json.loads(found)] for hit, found in distinct])


def run_discoveries(ledger: candidates.Ledger, run: str) -> set[tuple[str, schema.Discovery]]:
    """Return the ledger's discoveries tagged with the run as pairs of candidate id and discovery, which its result digest covers."""
    return {(key, found) for key, candidate in ledger.candidates.items() for found in candidate.discoveries if found.run == run}


def unpinned(pin: schema.SnowballRound, ledger: candidates.Ledger) -> list[str]:
    """Return the round's pinned includes the ledger holds no such decision for, and its parents that are no pinned include."""
    held = {
        (key, decision_sha256(decision))
        for key, candidate in ledger.candidates.items()
        for decision in candidate.decisions
        if (decision.outcome, decision.criteria_sha256) == ("include", pin.criteria_sha256)
    }
    lost = [key for key in pin.includes.items() if key not in held]
    return [key for key, _ in lost] + [f"parent {parent}" for parent in pin.parents if parent not in pin.includes]


def check_result(ledger: candidates.Ledger, record: schema.SearchRun) -> schema.SearchRun:
    """Return a run record whose result digest the ledger's discoveries of the run give (`run_discoveries`), refusing another one."""
    if result_sha256(run_discoveries(ledger, record.run)) != record.result_sha256:
        msg = f"run {record.run}: the ledger's discoveries of the run do not give its result digest {record.result_sha256}"
        raise ValueError(msg)
    return record


def pinned_predecessor(folder: Path, run: str, pin: schema.SnowballRound, ledger: candidates.Ledger) -> schema.SearchRun:
    """Return the record of round `run`'s predecessor, refusing one other than the pinned record or one `check_result` refuses.

    The one check of a chain link, which a repeat or resume of the round and the recall make before anything is
    requested or written: the record must have the pinned sha256 of its bytes, run, result digest and the level below the
    round's, so a chain of such links has no gap, swap or repeat down to its query run at level 0.
    """
    path = folder / candidates.FOLDER / candidates.RUNS / pin.predecessor / RUN_FILE
    data = path.read_bytes() if path.is_file() else b""
    record = schema.SearchRun.model_validate(store.parse_yaml(data.decode("utf-8"))) if data else None
    level = pin.level - 1  # the predecessor's level: 0 for a query run, its round's level otherwise
    found = None if record is None else (record.run, record.snowball.level if record.snowball is not None else 0, record.result_sha256)
    if record is None or found != (pin.predecessor, level, pin.predecessor_sha256) or _sha256_bytes(data) != pin.predecessor_record_sha256:
        msg = f"run {run} pins predecessor run {pin.predecessor} by its record and result digest, which no record of that run holds at level {level}"
        raise ValueError(msg)
    return check_result(ledger, record)


def check_chain(folder: Path, record: schema.SearchRun, ledger: candidates.Ledger) -> list[schema.SearchRun]:
    """Return the records of a complete run and its predecessors back to its query run, refusing what `check_result` or a link refuses.

    The one walk of a chain, each link checked by `pinned_predecessor`: a new round makes it from its predecessor, a
    repeat or resume of a round from its pinned predecessor and the recall from its last run, before anything is
    requested or written, so a lost or replaced record anywhere down the chain refuses them all.
    """
    records = [check_result(ledger, record)]
    while (pin := records[-1].snowball) is not None:  # each link one level down, so no gap, swap or repeat
        records.append(pinned_predecessor(folder, records[-1].run, pin, ledger))
    return records


def _check_run(run: str) -> None:
    """Refuse a run id that does not match `schema.SEARCH_RUN_PATTERN`."""
    if not re.fullmatch(schema.SEARCH_RUN_PATTERN, run):
        msg = f"run id {run!r} does not match {schema.SEARCH_RUN_PATTERN}"
        raise ValueError(msg)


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


def _candidate(data: Mapping[str, Any], discovery: schema.Discovery) -> schema.Candidate | None:
    """Return the candidate of an OpenAlex work object with its one discovery, or None for an unusable one (module principles)."""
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


@dataclass
class _Run:
    """The state of a search run while it holds the project lock: the ledger it passes on, what its record holds and the stored record."""

    folder: Path
    run: str
    plan_sha256: str | None  # a query run's plan digest
    snowball: schema.SnowballRound | None  # a round's pins
    settings: schema.SearchSettings
    client: http.JsonClient
    works: Mapping[str, schema.Work]
    ledger: candidates.Ledger
    stored: schema.SearchRun | None  # the run's `run.yaml` before this call, which pins it (module Notes: Replay)
    requests: list[schema.RunRequest] = field(default_factory=list)
    counts: Counter[str] = field(default_factory=Counter)
    truncated: list[str] = field(default_factory=list)
    unresolved: list[str] = field(default_factory=list)
    results: set[tuple[str, schema.Discovery]] = field(default_factory=set)  # (candidate id, discovery) of every usable hit

    def pinned(self) -> bool:
        """Return whether the stored record still holds the run: it is complete, or the run has not reproduced all its requests yet."""
        return self.stored is not None and (self.stored.status == "complete" or len(self.requests) < len(self.stored.requests))

    def write(self, status: Literal["running", "complete", "stopped"], reason: str | None = None) -> schema.SearchRun:
        """Write `run.yaml` with the status, unless the stored record still holds the run, and return the record.

        A complete record's result digest covers the ledger's discoveries of the run (`run_discoveries`); one that is no
        usable hit of this call refuses the completion before anything is written (module Notes: Run record).
        """
        found = run_discoveries(self.ledger, self.run) if status == "complete" else set()
        if unexplained := sorted({key for key, _ in found - self.results}):
            msg = (
                f"run {self.run} does not reproduce the ledger's discoveries of the run on {', '.join(unexplained)}; its record stays "
                "as it is, and a new run id starts afresh once the folder of an unfinished round is removed"
            )
            raise ValueError(msg)
        result = result_sha256(found) if status == "complete" else None
        record = schema.SearchRun(
            run=self.run,
            plan_sha256=self.plan_sha256,
            snowball=self.snowball,
            settings=self.settings,
            status=status,
            reason=reason,
            seeds_unresolved=list(self.unresolved),
            requests=list(self.requests),
            counts=dict(sorted(self.counts.items())),
            truncated=list(self.truncated),
            result_sha256=result,
        )
        if not self.pinned():
            store.write_record(
                self.folder / candidates.FOLDER / candidates.RUNS / self.run / RUN_FILE, record, temporary=self.folder / common.locks.SLOT
            )
        return record

    def get(self, kind: _Kind, path: str, params: Mapping[str, str] | None = None) -> dict[str, Any] | None:
        """Return the answer of a request through the client once the record holds the request, refusing one the stored record does not pin.

        A list answer (every kind but `seed`) without a results list raises `http.SourceError` before the record holds
        the request, and the client forgets the answer, so a resume sends the request again.
        """
        data = self.client.get(openalex.HOST, path, params)
        url = http.request_url(openalex.HOST, path, params)
        if kind != "seed" and not isinstance((data or {}).get("results"), list):
            self.client.forget(openalex.HOST, path, params)
            msg = f"{url}: OpenAlex answered without a results list"
            raise http.SourceError(msg)
        request = schema.RunRequest(kind=kind, url=url, sha256=None if data is None else _sha256(data))
        index = len(self.requests)
        if self.stored is not None and self.pinned() and self.stored.requests[index : index + 1] != [request]:
            msg = f"run {self.run}: request {index} ({request.url}) does not reproduce the record; a changed answer or traversal needs a new run id"
            raise ValueError(msg)
        self.requests.append(request)
        self.write("running")  # the checkpoint: no hit of an answer reaches the ledger before the record holds its request
        return data

    def verify(self) -> None:
        """Request every request of the stored record again by its URL and refuse an answer of another digest, before anything is written."""
        for index, recorded in enumerate(self.stored.requests if self.stored is not None else []):
            url = urllib.parse.urlsplit(recorded.url)
            data = self.client.get(openalex.HOST, urllib.parse.unquote(url.path), dict(urllib.parse.parse_qsl(url.query, keep_blank_values=True)))
            if (None if data is None else _sha256(data)) != recorded.sha256:
                msg = f"run {self.run}: request {index} ({recorded.url}) does not reproduce the record; a changed answer needs a new run id"
                raise ValueError(msg)

    def page(self, kind: Literal["query", "parents", "references", "citations"], params: Mapping[str, str]) -> tuple[list[object], object]:
        """Return the results of a `/works` list request, whose list `get` checked, and its `meta.next_cursor` (None when absent)."""
        data = self.get(kind, "/works", params) or {}  # never empty: `get` refuses a list answer without a results list
        meta = data.get("meta")
        return data.get("results", []), meta.get("next_cursor") if isinstance(meta, dict) else None

    def paged(self, kind: Literal["query", "citations"], params: Mapping[str, str], pages: int, label: str) -> Iterator[object]:
        """Yield the results of at most `pages` cursor pages in order, the next page requested once the caller took the page before.

        A list that has more after them is listed as truncated.
        """
        cursor: object = "*"
        for _ in range(pages):
            page, cursor = self.page(kind, {**params, "cursor": str(cursor)})
            yield from page
            if not page or not isinstance(cursor, str):
                return
        if pages:
            self.truncated.append(f"{label}: more than {pages} pages")

    def hit(self, data: object, discovery: schema.Discovery) -> None:
        """Record a hit with its discovery, or count it unusable; a repeat of a complete run records nothing (module Notes: Replay)."""
        self.counts[f"{discovery.route} level {discovery.level}"] += 1
        if not isinstance(data, dict) or (candidate := _candidate(data, discovery)) is None:
            self.counts["unusable"] += 1
            return
        if self.stored is None or self.stored.status != "complete":
            outcome, self.ledger = candidates.record(self.folder, self.ledger, candidate, self.works)
            self.counts[outcome] += 1
        self.results.add((candidate.id, discovery))

    def seed(self, seed: str) -> None:
        """Resolve a seed by OpenAlex id or DOI and record it; an unresolved one (404, or another work answered) is listed (Notes: Requests)."""
        by_id = re.fullmatch(schema.OPENALEX_ID_PATTERN, seed) is not None
        data = self.get("seed", f"/works/{seed}" if by_id else f"/works/doi:{seed}")
        if data is None:
            self.unresolved.append(seed)
            return
        doi = _text(data.get("doi"))
        if (openalex.short_id(data.get("id")) if by_id else doi and schema.normalize_doi(doi)) != seed:  # not the requested work
            self.counts["unrequested"] += 1
            self.unresolved.append(seed)
            return
        self.hit(data, schema.Discovery(run=self.run, route="seed", level=0))

    def query(self, planned: schema.PlannedQuery) -> None:
        """Read the pages of a planned query, recording each page's hits, ranked across the pages, before the next page."""
        params = {"search": planned.query, "per_page": str(_PAGE), "select": SELECT}
        found = {"run": self.run, "route": "query", "question": planned.question, "query": planned.query, "level": 0}
        for rank, item in enumerate(self.paged("query", params, self.settings.pages_per_query, f"query {planned.query!r}"), start=1):
            self.hit(item, schema.Discovery.model_validate({**found, "rank": rank}))

    def requested(self, results: list[object], batch: Sequence[str]) -> Iterator[object]:
        """Yield the results of a lookup by id that its batch asked for, counting each other work `unrequested` (module Notes: Requests)."""
        for item in results:
            if isinstance(item, dict) and openalex.short_id(item.get("id")) not in batch:
                self.counts["unrequested"] += 1
            else:
                yield item

    def expand(self, parent: str, references: tuple[str, ...], level: int) -> None:
        """Record the references, then the citations of a parent at the level (module Notes: Requests)."""
        limit = self.settings.references_per_parent
        if len(references) > limit:
            self.truncated.append(f"level {level} parent {parent}: {len(references) - limit} references beyond references_per_parent {limit}")
        references = references[:limit]
        for start in range(0, len(references), _BATCH):
            batch = references[start : start + _BATCH]
            params = {"filter": "openalex:" + "|".join(batch), "per_page": str(_BATCH), "select": SELECT}
            results, _ = self.page("references", params)
            for item in self.requested(results, batch):  # a work the batch did not ask for is no reference of the parent
                self.hit(item, schema.Discovery(run=self.run, route="reference", parent=parent, level=level))
        params = {"filter": f"cites:{parent}", "sort": "cited_by_count:desc", "per_page": str(_PAGE), "select": SELECT}
        for item in self.paged("citations", params, self.settings.citation_pages_per_parent, f"level {level} parent {parent} citations"):
            if isinstance(item, dict) and parent in _references(item):
                self.hit(item, schema.Discovery(run=self.run, route="citation", parent=parent, level=level))
            else:  # a row whose own `referenced_works` does not list the parent: counted, not recorded, and the round goes on
                self.counts["citation_unconfirmed"] += 1

    def snowball_round(self, pinned: schema.SnowballRound) -> None:
        """Read the pinned parents' references in batches, then expand each parent in order (module Notes: Requests)."""
        references: dict[str, tuple[str, ...]] = {}
        for start in range(0, len(pinned.parents), _BATCH):
            batch = pinned.parents[start : start + _BATCH]
            params = {"filter": "openalex:" + "|".join(batch), "per_page": str(_BATCH), "select": PARENT_SELECT}
            results, _ = self.page("parents", params)
            answered = self.requested(results, batch)  # only its own batch's parents: no answer replaces another batch's references
            references |= {short: _references(item) for item in answered if isinstance(item, dict) and (short := openalex.short_id(item.get("id")))}
        for parent in pinned.parents:
            if parent not in references:
                self.truncated.append(f"level {pinned.level} parent {parent}: not returned by OpenAlex, no references read")
            self.expand(parent, references.get(parent, ()), pinned.level)


def _sha256_bytes(data: bytes) -> str:
    """Return the sha256 of the bytes."""
    return hashlib.sha256(data).hexdigest()


def _record(path: Path) -> schema.SearchRun:
    """Return the run record at `<run>/run.yaml`, refusing one that names another run: a run's record stays in its own folder."""
    record = schema.SearchRun.model_validate(store.read_yaml(path))
    if record.run != path.parent.name:
        msg = f"{path} holds the record of run {record.run}, not of run {path.parent.name}; a run's record stays in its own folder"
        raise ValueError(msg)
    return record


def _records(folder: Path) -> list[schema.SearchRun]:
    """Return the run record of every search run of the project that wrote one, in run id order (`_record`)."""
    return [_record(path) for path in sorted((folder / candidates.FOLDER / candidates.RUNS).glob(f"*/{RUN_FILE}"))]


def load_run(folder: Path, run: str) -> schema.SearchRun:
    """Return the record of a search run of the project, which names its own run (`_record`), refusing a malformed run id or a run without record."""
    _check_run(run)
    path = folder / candidates.FOLDER / candidates.RUNS / run / RUN_FILE
    if not path.is_file():
        msg = f"project {folder} has no search run {run}: {path} is missing"
        raise ValueError(msg)
    return _record(path)


def _screening(folder: Path, screening: Path) -> tuple[str, str, str, list[Any], str | None, object]:
    """Return the sha256 of a screening run's `run.yaml` and journal, its criteria digest, journal entries, scoped run and its result.

    The scoped run is None for a screening without `--search-run`, its result the value the plan holds as the result
    digest it screened (None without one); an incomplete apply is refused (module Notes: Screening evidence).
    """
    paths = [screening / name for name in SCREENING_FILES]
    if missing := [path.name for path in paths if not path.is_file()]:
        msg = f"screening run {screening} has no {', '.join(missing)}; a round starts only after a completed screening apply"
        raise ValueError(msg)
    plan, journal, report = (path.read_bytes() for path in paths)
    try:
        data, written = store.parse_yaml(plan.decode("utf-8")), json.loads(journal)
    except (ValueError, yaml.YAMLError):  # invalid UTF-8 and JSON are ValueErrors
        data = written = None
    pinned = data.get("screening") if isinstance(data, dict) and data.get("items") == "screening" else None
    criteria = pinned.get("criteria_sha256") if isinstance(pinned, dict) else None
    scoped = pinned.get("search_run") if isinstance(pinned, dict) else None
    result = pinned.get("search_result_sha256") if isinstance(pinned, dict) else None
    applied = (
        isinstance(written, dict)
        and written.get("screening") is True
        and (written.get("run"), written.get("project")) == (screening.resolve().name, str(folder.resolve()))
        and isinstance(staged := written.get("report"), dict)
        and staged.get("sha256") == _sha256_bytes(report)
    )
    entries = written.get("files") if isinstance(written, dict) else None
    if not isinstance(criteria, str) or not applied or not isinstance(entries, list):
        msg = f"screening run {screening} holds no completed screening apply of {folder}: a screening plan, its journal for this project, its report"
        raise ValueError(msg)
    return _sha256_bytes(plan), _sha256_bytes(journal), criteria, entries, scoped if isinstance(scoped, str) else None, result


def _check_applied(screening: Path, entries: list[Any], ledger: candidates.Ledger) -> None:
    """Refuse a screening apply whose staged payload is not the journaled one, or whose decision its candidate no longer holds.

    A decision is compared by its identity (`decision_sha256`), so later decisions may follow it (module Notes: Screening
    evidence).
    """
    for entry in entries:
        data = (screening / entry["staged"]).read_bytes()
        if _sha256_bytes(data) != entry["new"]:
            msg = f"screening run {screening.name}: its staged payload {entry['staged']} is not the one its apply journal names"
            raise ValueError(msg)
        staged = schema.Candidate.model_validate(store.parse_yaml(data.decode("utf-8")))
        decisions = ledger.candidates[staged.id].decisions if staged.id in ledger.candidates else []
        if decision_sha256(staged.decisions[-1]) not in map(decision_sha256, decisions):
            msg = f"screening run {screening.name}: {staged.id} no longer holds the decision its apply wrote; restore its file, or screen again"
            raise ValueError(msg)


def _pin(folder: Path, screening: Path, project: store.Project, ledger: candidates.Ledger) -> schema.SnowballRound:
    """Return the pins of a new round after the screening run (module Notes: Rounds), refusing one the project does not allow."""
    records, runs = _records(folder), folder / candidates.FOLDER / candidates.RUNS
    pins = {record.run: record.snowball for record in records if record.snowball is not None}
    if unfinished := [record.run for record in records if record.run in pins and record.status != "complete"]:
        msg = (
            f"round {', '.join(unfinished)} of {folder} is unfinished; resume it before a new round, or, when its completion is"
            f" refused, remove its folder under {runs} and start the round under a new run id"
        )
        raise ValueError(msg)
    name = screening.resolve().name
    if used := [run for run, pin in pins.items() if pin.screening == name]:
        msg = f"screening run {name} started round {used[0]} already; a new round follows a new screening"
        raise ValueError(msg)
    plan_sha256, apply_sha256, screened, entries, scoped, result = _screening(folder, screening)
    if scoped is None:
        msg = f"screening run {name} names no search run; screen again with --search-run <the predecessor run> before a new round"
        raise ValueError(msg)
    predecessor = next((record for record in records if record.run == scoped), None)
    if predecessor is None or (digest := predecessor.result_sha256) is None:
        msg = f"screening run {name} screened search run {scoped}, which is no complete search run of {folder}"
        raise ValueError(msg)
    if digest != result:  # the run's record holds another result than the one screened: a capture under its id since then
        msg = f"screening run {name} screened another result of search run {scoped}; screen run {scoped} again with --search-run {scoped}"
        raise ValueError(msg)
    if scoped in {pin.predecessor for pin in pins.values()}:
        msg = f"search run {scoped}, which screening run {name} screened, is followed by a round already; no second round follows it"
        raise ValueError(msg)
    check_chain(folder, predecessor, ledger)
    if predecessor.snowball is not None and not predecessor.snowball.parents:
        msg = f"round {predecessor.run} had no parent and ends the chain of {folder}; no round follows it"
        raise ValueError(msg)
    level = 1 + (predecessor.snowball.level if predecessor.snowball is not None else 0)
    if level > project.settings.search.depth:
        msg = f"a round after run {predecessor.run} would be level {level}, beyond the project's search depth {project.settings.search.depth}"
        raise ValueError(msg)
    criteria = candidates.criteria_sha256(project.settings)
    if screened != criteria:
        msg = f"screening run {name} screened under criteria {screened}, the current ones are {criteria}; screen again before a new round"
        raise ValueError(msg)
    _check_applied(screening, entries, ledger)
    includes = {
        key: decision_sha256(decision)
        for key, candidate in ledger.candidates.items()
        if (decision := candidates.current(candidate, criteria)) is not None and decision.outcome == "include"
    }
    left_out = {exclusion.candidate for exclusion in ledger.exclusions} | {parent for pin in pins.values() for parent in pin.parents}
    eligible = sorted(
        (key for key in includes if key not in left_out and not candidates.held(ledger.candidates[key], project.works)), key=lambda key: int(key[1:])
    )
    limit = project.settings.search.parents_per_level
    return schema.SnowballRound(
        level=level,
        predecessor=predecessor.run,
        predecessor_sha256=digest,
        predecessor_record_sha256=_sha256_bytes((runs / predecessor.run / RUN_FILE).read_bytes()),
        screening=name,
        screening_plan_sha256=plan_sha256,
        screening_apply_sha256=apply_sha256,
        criteria_sha256=criteria,
        includes=includes,
        parents=eligible[:limit],
        overflow=eligible[limit:],
    )


def _check_pins(folder: Path, run: str, screening: Path, pinned: schema.SnowballRound, ledger: candidates.Ledger) -> None:
    """Refuse a repeat or resume of a round whose screening run, predecessor record or ledger no longer gives its pins (module Notes: Replay)."""
    digests = (pinned.screening_plan_sha256, pinned.screening_apply_sha256)
    if screening.resolve().name != pinned.screening or _screening(folder, screening)[:2] != digests:
        msg = f"run {run} pins screening run {pinned.screening} by the digests of its plan and apply journal, which {screening} does not give"
        raise ValueError(msg)
    check_chain(folder, pinned_predecessor(folder, run, pinned, ledger), ledger)
    if lost := unpinned(pinned, ledger):
        msg = (
            f"round {run}: the ledger does not give its pinned screening evidence for {', '.join(lost)}; restore the ledger, "
            "or remove the folder of an unfinished round for a new one"
        )
        raise ValueError(msg)


def _create(folder: Path, directory: Path) -> None:
    """Create a run folder and the missing folders above it, then sync each folder of its path up to the mount, existing ones too.

    So no discovery outlives the run folder in a crash, also after a kill between an earlier `mkdir` and its sync
    (`common.files.ensure_folders`). A missing ledger is created first, with its empty exclusions
    (`project_candidates.create`).
    """
    candidates.create(folder)
    common.files.ensure_folders(directory)


def _open(folder: Path, run: str) -> tuple[store.Project, candidates.Ledger, Path, schema.SearchRun | None]:
    """Return the project, ledger, run folder and stored record, refusing a project without search and a record of another run or settings.

    A run without record whose discoveries the ledger holds already is refused too: its record is lost, not new.
    """
    project = store.load_project(folder)
    if not project.settings.search_allowed:
        msg = f"project {folder} does not allow search (search_allowed: false)"
        raise ValueError(msg)
    ledger = candidates.load(folder)
    directory = folder / candidates.FOLDER / candidates.RUNS / run
    stored = _record(directory / RUN_FILE) if (directory / RUN_FILE).exists() else None
    if stored is None and run_discoveries(ledger, run):
        msg = f"run {run} has no record {directory / RUN_FILE} but discoveries in the ledger; restore the run's record, or use a new run id"
        raise ValueError(msg)
    if stored is not None and stored.settings != project.settings.search:
        msg = f"run {run} was recorded with other search settings in {directory / RUN_FILE}; changed search settings need a new run id"
        raise ValueError(msg)
    return project, ledger, directory, stored


def _execute(state: _Run, search: Callable[[], None]) -> schema.SearchRun:
    """Reproduce the stored requests, write the record as running, search, and return the complete record, or the stored one a repeat reproduced.

    Module Notes: Replay.
    """
    state.verify()
    state.write("running")
    try:
        search()
    except http.SourceError as error:
        state.write("stopped", str(error))
        raise
    record = state.write("complete")
    stored = state.stored
    if stored is None or not state.pinned():
        return record
    if stored.status != "complete" or record.model_dump(exclude={"counts"}) != stored.model_dump(exclude={"counts"}):
        msg = f"run {state.run} does not reproduce its record {RUN_FILE}; a changed answer or traversal needs a new run id"
        raise ValueError(msg)
    return stored


def load_plan(folder: Path, path: Path) -> schema.SearchPlan:
    """Read a search plan file and check it against the project's guiding questions.

    Raises
    ------
    ValueError
        If the file is no YAML document (naming the file, the `yaml.YAMLError` chained) or no valid `SearchPlan`
        (pydantic's error lists its violations), or a guiding question has no query or more than two, a query names an
        unknown question, or two queries are equal after casefolding and collapsing whitespace; one error lists every
        violation of these checks.

    """
    try:
        data = store.read_yaml(path)
    except yaml.YAMLError as error:
        msg = f"Invalid search plan {path}: {' '.join(str(error).split())}"
        raise ValueError(msg) from error
    plan = schema.SearchPlan.model_validate(data)
    questions = [question.id for question in store.load_project(folder).taxonomy.guiding_questions]
    per_question = Counter(planned.question for planned in plan.queries)
    errors = [f"guiding question {question!r} has no query" for question in questions if not per_question[question]]
    errors += [
        f"guiding question {question!r} has {per_question[question]} queries, at most {MAX_QUERIES_PER_QUESTION}"
        for question in questions
        if per_question[question] > MAX_QUERIES_PER_QUESTION
    ]
    seen: dict[str, int] = {}
    for index, planned in enumerate(plan.queries):
        if planned.question not in questions:
            errors.append(f"queries[{index}]: {planned.question!r} is no guiding question")
        key = " ".join(planned.query.split()).casefold()
        if (first := seen.setdefault(key, index)) != index:
            errors.append(f"queries[{index}]: the query repeats queries[{first}]")
    if errors:
        raise ValueError("\n".join([f"Invalid search plan {path}:", *(f"- {error}" for error in errors)]))
    return plan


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


def run_search(folder: Path, run: str, plan: schema.SearchPlan, client: http.JsonClient) -> schema.SearchRun:
    """Run a query run of the project, its seeds and query pages at level 0, and return its run record (module Notes).

    Parameters
    ----------
    folder : Path
        Project folder; it must lie on a local file system.
    run : str
        Run id (`schema.SEARCH_RUN_PATTERN`), the folder `candidates/runs/<run>/` and every discovery's run.
    plan : schema.SearchPlan
        The accepted plan (`load_plan`); a new run stores it as `plan.yaml` before its first request.
    client : http.JsonClient
        The request client; its cache folder decides between replay and a fresh capture.

    Returns
    -------
    schema.SearchRun
        The record written, or the stored record of a complete run that this repeat reproduced (module Notes: Replay).

    Raises
    ------
    ValueError
        If the run id is malformed, the project does not allow search or does not load, the ledger does not load, the
        run has no record but the ledger holds discoveries of it, the run's stored plan or its stored record's
        `plan_sha256` differs from `plan` (by the sha256 of its canonical JSON), its stored record is another run's, holds
        other search settings than the project or has no `plan.yaml` beside it, or the run does not reproduce the
        requests and answers its stored record pins; the stored record then stays as it is (module Notes: Replay); or, at
        the end, the ledger holds a discovery of the run that is no hit the run reproduced, which leaves the record as it
        is (module Notes: Run record).
    common.locks.LockError
        If the project lock is held, a review apply is pending recovery (`common.locks.hold_project`) or the folder lies
        on no local file system.
    http.SourceError
        If a request fails or a list answer has no results list; `run.yaml`
        is written as `stopped` with the reason first, unless the run's stored record still holds it, which then stays as
        it is.

    """
    _check_run(run)
    common.locks.require_local(folder)
    with common.locks.hold_project(folder, _HELD):
        project, ledger, directory, stored = _open(folder, run)
        digest = _sha256(plan.model_dump(mode="json"))
        if stored is not None and stored.plan_sha256 != digest:
            msg = f"run {run} was recorded with another plan in {directory / RUN_FILE}; a changed plan needs a new run id"
            raise ValueError(msg)
        if (directory / PLAN_FILE).exists():
            stored_plan = schema.SearchPlan.model_validate(store.read_yaml(directory / PLAN_FILE))
            if _sha256(stored_plan.model_dump(mode="json")) != digest:
                msg = f"run {run} has another plan in {directory / PLAN_FILE}; a changed plan needs a new run id"
                raise ValueError(msg)
        elif stored is not None:
            msg = f"run {run} has a record but no plan {directory / PLAN_FILE}; restore that plan file or use a new run id"
            raise ValueError(msg)
        else:
            _create(folder, directory)
            store.write_record(directory / PLAN_FILE, plan, temporary=folder / common.locks.SLOT)
        state = _Run(folder, run, digest, None, project.settings.search, client, project.works, ledger, stored)

        def search() -> None:
            for seed in plan.seeds:
                state.seed(seed)
            for planned in plan.queries:
                state.query(planned)

        return _execute(state, search)


def run_round(folder: Path, run: str, screening: Path, client: http.JsonClient) -> schema.SearchRun:
    """Run a snowball round of the project after an applied screening and return its run record (module Notes).

    Parameters
    ----------
    folder : Path
        Project folder; it must lie on a local file system.
    run : str
        Run id (`schema.SEARCH_RUN_PATTERN`) of the round, the folder `candidates/runs/<run>/` and every discovery's run.
    screening : Path
        The screening run folder whose apply decided the includes, scoped to the predecessor (`--search-run`); a repeat
        names the one its record pins.
    client : http.JsonClient
        The request client; its cache folder decides between replay and a fresh capture.

    Returns
    -------
    schema.SearchRun
        The record written, or the stored record of a complete round that this repeat reproduced.

    Raises
    ------
    ValueError
        If the run id is malformed, the project does not allow search or does not load, the ledger or a run record does
        not load, the run is a query run, has no record but discoveries in the ledger, or its record is another run's or
        pins other settings, a screening the given one does not give (by name and the digests of its plan and journal),
        a predecessor record other than the pinned one or whose result the ledger no longer gives (`pinned_predecessor`),
        a link below it back to the query run that does not hold so (`check_chain`), or includes and parents the ledger
        no longer gives (`unpinned`), or it does not reproduce its requests and answers or the ledger's discoveries of
        the run, as `run_search`; for a new round, if another round is unfinished, the screening started a round
        already, holds no completed apply of this project or one whose decisions the ledger no longer holds (module
        Notes: Screening evidence), names no search run, or names one without complete record, whose record holds
        another result digest than the screening pinned, or followed by a round already, that run is a round without
        parents or one whose chain back to its query run does not hold (`check_chain`), the level would exceed the
        depth, or the screening screened under other criteria than the current ones.
    common.locks.LockError
        As `run_search`.
    http.SourceError
        As `run_search`.

    """
    _check_run(run)
    common.locks.require_local(folder)
    with common.locks.hold_project(folder, _HELD):
        project, ledger, directory, stored = _open(folder, run)
        if (stored is not None and stored.snowball is None) or (directory / PLAN_FILE).exists():
            msg = f"run {run} is a query run; a round takes a new run id"
            raise ValueError(msg)
        pinned = stored.snowball if stored is not None else None
        if pinned is None:
            pinned = _pin(folder, screening, project, ledger)
        else:
            _check_pins(folder, run, screening, pinned, ledger)
        _create(folder, directory)
        state = _Run(folder, run, None, pinned, project.settings.search, client, project.works, ledger, stored)
        return _execute(state, lambda: state.snowball_round(pinned))
