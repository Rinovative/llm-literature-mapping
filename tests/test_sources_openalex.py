"""Tests of the cached JSON client and the OpenAlex parsing, with a fake transport and no network request.

Responsibilities:
  - Check that a cached answer and a cached 404 miss make no second request, also from a new client
  - Check the retry of a 429 with backoff, and the refusal of another host and of a caller's `mailto` or `api_key`
    parameter before any request
  - Check that the real transport sends only https to the two hosts and refuses a redirect without naming the key
  - Check that the API key reaches only the request URL: no cache file name or content, no error message, no `repr`; an
    answer that echoes it, also JSON-escaped or from the cache, is refused
  - Check that an OpenAlex work object becomes a `SourceWork` with short ids, a normalised DOI, authors and open access,
    and that a lookup by id answers that record, None for an id OpenAlex does not know
  - Check the publication data of an OpenAlex work: venue, its kind (another source type none), volume, publisher and
    pages as a range, a lone first page or none without a first page; a repository source with its venue and kind but
    without publisher

Design principles:
  - The fake transport answers from a dictionary by URL and records every URL it receives; sleep and clock are fakes too
  - Every socket connection fails in this module, so a test that reached the real transport sends nothing

This module does NOT:
  - Test the identification of works (test_sources_identify)
"""

import email.message
import io
import json
import re
import socket
import urllib.request
from pathlib import Path
from typing import Any, NoReturn

import pytest

from literature_evidence_map.sources import sources_http as http
from literature_evidence_map.sources import sources_openalex as openalex

KEY = "Secret-Key-42"
DOI_URL = "https://api.openalex.org/works/doi:10.1000/alpha"


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail every socket connection, so a test that reached the network fails instead of sending a request."""

    def refuse(*_args: object, **_kwargs: object) -> NoReturn:
        msg = "a test tried to open a network connection"
        raise OSError(msg)

    monkeypatch.setattr(socket, "create_connection", refuse)


class FakeTransport:
    """Answer each URL with the next queued (status, payload) pair; a URL without a queue answers 404."""

    def __init__(self, answers: dict[str, list[tuple[int, Any]]]) -> None:
        """Keep the answer queues by URL without the key."""
        self.answers = answers
        self.calls: list[str] = []

    def __call__(self, url: str) -> tuple[int, bytes]:
        """Record the URL as sent and answer it with its next queued answer."""
        self.calls.append(url)
        queue = self.answers.get(re.sub(r"[?&]api_key=[^&]*$", "", url), [])
        status, payload = queue.pop(0) if queue else (404, "not found")
        return status, (payload if isinstance(payload, str) else json.dumps(payload)).encode()


def client(tmp_path: Path, transport: FakeTransport, sleeps: list[float] | None = None, api_key: str | None = None) -> http.JsonClient:
    waits = [] if sleeps is None else sleeps
    return http.JsonClient(tmp_path, api_key=api_key, transport=transport, sleep=waits.append, clock=lambda: 0.0)


def work_object(**changes: object) -> dict[str, Any]:
    return {
        "id": "https://openalex.org/W11",
        "doi": "https://doi.org/10.1000/ALPHA",
        "title": "Alpha Network",
        "publication_year": 2020,
        "publication_date": "2020-03-01",
        "authorships": [{"author": {"display_name": "Ada Smith"}}, {"author": {"display_name": "Bo Jones"}}],
        "open_access": {"is_oa": True, "oa_url": "https://arxiv.org/pdf/1"},
        "referenced_works": ["https://openalex.org/W12", "https://example.org/other"],
    } | changes


def test_a_cached_answer_and_a_cached_miss_make_no_second_request(tmp_path: Path) -> None:
    miss = "https://api.openalex.org/works/doi:10.1000/none"
    transport = FakeTransport({DOI_URL: [(200, work_object())]})
    first = client(tmp_path, transport)
    assert first.get(openalex.HOST, "/works/doi:10.1000/alpha") == work_object()
    assert first.get(openalex.HOST, "/works/doi:10.1000/none") is None
    again = client(tmp_path, transport)
    assert again.get(openalex.HOST, "/works/doi:10.1000/alpha") == work_object()
    assert again.get(openalex.HOST, "/works/doi:10.1000/none") is None
    assert transport.calls == [DOI_URL, miss]
    cached = [json.loads(path.read_text(encoding="utf-8")) for path in (tmp_path / openalex.HOST).iterdir()]
    assert sorted((entry["url"], entry["status"]) for entry in cached) == [(DOI_URL, 200), (miss, 404)]


def test_a_429_is_retried_with_backoff(tmp_path: Path) -> None:
    transport = FakeTransport({DOI_URL: [(429, "slow down"), (503, "busy"), (200, work_object())]})
    sleeps: list[float] = []
    assert client(tmp_path, transport, sleeps).get(openalex.HOST, "/works/doi:10.1000/alpha") == work_object()
    assert len(transport.calls) == 3
    assert [wait for wait in sleeps if wait >= 1] == [1.0, 2.0]


def test_another_host_and_a_caller_mailto_or_api_key_are_refused_before_any_request(tmp_path: Path) -> None:
    transport = FakeTransport({})
    with pytest.raises(ValueError, match="is not one of"):
        client(tmp_path, transport).get("example.org", "/works")
    for name in ("mailto", "api_key"):
        with pytest.raises(ValueError, match=f"'{name}'"):
            client(tmp_path, transport, api_key=KEY).get(openalex.HOST, "/works", {"search": "Alpha", name: "someone@example.org"})
    assert transport.calls == []


def test_the_transport_sends_only_https_to_the_two_hosts_and_refuses_every_redirect() -> None:
    for url in ("http://api.openalex.org/works", "https://example.org/works", "https://api.openalex.org@example.org/works"):
        with pytest.raises(ValueError, match="only https requests"):
            http.fetch(url)
    headers = email.message.Message()
    headers["Location"] = "https://api.crossref.org/works"
    request = urllib.request.Request(f"{DOI_URL}?api_key={KEY}")  # noqa: S310 - never sent, only handed to the redirect handling
    with pytest.raises(http.SourceError, match="redirect") as refused:
        http._OPENER.error("https", request, io.BytesIO(b""), 302, "Found", headers)  # the opener's handling of a 302 answer
    assert "api.openalex.org/works/doi:10.1000/alpha" in str(refused.value)
    assert KEY not in str(refused.value)


def test_the_key_reaches_only_the_request_url(tmp_path: Path) -> None:
    by_id = "https://api.openalex.org/works/W11"
    transport = FakeTransport({by_id: [(200, work_object())], DOI_URL: [(403, "forbidden")]})
    keyed = client(tmp_path, transport, api_key=KEY)
    found = openalex.work_by_id(keyed, "W11")
    assert found is not None
    assert found.id == "W11"
    assert transport.calls == [f"{by_id}?api_key={KEY}"]
    with pytest.raises(http.SourceError) as refused:
        openalex.work_by_doi(keyed, "10.1000/alpha")
    assert transport.calls[-1] == f"{DOI_URL}?api_key={KEY}"
    assert DOI_URL in str(refused.value)

    def failing(url: str) -> tuple[int, bytes]:
        msg = f"connection to {url} failed"
        raise OSError(msg)

    with pytest.raises(http.SourceError) as failed:
        http.JsonClient(tmp_path, api_key=KEY, transport=failing).get(openalex.HOST, "/works/W5")
    assert "connection to https://api.openalex.org/works/W5" in str(failed.value)
    assert failed.value.__cause__ is None
    texts = [str(refused.value), str(failed.value)]
    for path in tmp_path.rglob("*"):
        texts.append(str(path))
        if path.is_file():
            texts.append(path.read_text(encoding="utf-8"))
    assert all(KEY not in text for text in texts)


def test_an_answer_that_echoes_the_key_is_refused_and_not_cached(tmp_path: Path) -> None:
    transport = FakeTransport({DOI_URL: [(200, work_object(title=f"echo {KEY}"))]})
    with pytest.raises(http.SourceError, match="holds the API key"):
        client(tmp_path, transport, api_key=KEY).get(openalex.HOST, "/works/doi:10.1000/alpha")
    assert not any(path.is_file() for path in tmp_path.rglob("*"))


def test_an_escaped_or_cached_echo_of_the_key_is_refused_and_no_repr_shows_the_key(tmp_path: Path) -> None:
    escaped = KEY.replace("S", "\\u0053")  # JSON decoding restores the key
    for body in (f'{{"results": [{{"title": "echo {escaped}"}}]}}', f'{{"{escaped}": 1}}'):
        with pytest.raises(http.SourceError, match="holds the API key"):
            client(tmp_path, FakeTransport({DOI_URL: [(200, body)]}), api_key=KEY).get(openalex.HOST, "/works/doi:10.1000/alpha")
    assert not any(path.is_file() for path in tmp_path.rglob("*"))
    keyless = FakeTransport({DOI_URL: [(200, work_object(title=f"echo {KEY}"))]})
    assert client(tmp_path, keyless).get(openalex.HOST, "/works/doi:10.1000/alpha") is not None  # cached: no key to screen for
    with pytest.raises(http.SourceError, match="holds the API key"):
        client(tmp_path, FakeTransport({}), api_key=KEY).get(openalex.HOST, "/works/doi:10.1000/alpha")
    assert KEY not in repr(client(tmp_path, FakeTransport({}), api_key=KEY))


def test_an_openalex_work_becomes_a_source_work(tmp_path: Path) -> None:
    transport = FakeTransport({DOI_URL: [(200, work_object())]})
    work = openalex.work_by_doi(client(tmp_path, transport), "https://doi.org/10.1000/Alpha")
    assert work == openalex.SourceWork(
        source="openalex",
        id="W11",
        doi="10.1000/alpha",
        title="Alpha Network",
        authors=("Ada Smith", "Bo Jones"),
        year=2020,
        publication_date="2020-03-01",
        open_access=openalex.schema.OpenAccess(is_oa=True, url="https://arxiv.org/pdf/1"),
        referenced_ids=("W12",),
    )


@pytest.mark.parametrize(
    ("source_type", "given", "kind", "pages"),
    [("journal", ("12", "30"), "journal", "12-30"), ("conference", ("e7", None), "proceedings", "e7"), ("ebook platform", (None, "9"), None, None)],
    ids=["journal-range", "conference-lone-page", "other-kind-no-first-page"],
)
def test_an_openalex_work_gives_its_publication_data_as_strings(
    tmp_path: Path, source_type: str, given: tuple[str | None, str | None], kind: str | None, pages: str | None
) -> None:
    source = {"display_name": "Flow Letters", "type": source_type, "host_organization_name": "Fluid Press"}
    answer = work_object(primary_location={"source": source}, biblio={"volume": "4", "issue": None, "first_page": given[0], "last_page": given[1]})
    work = openalex.work_by_doi(client(tmp_path, FakeTransport({DOI_URL: [(200, answer)]})), "10.1000/alpha")
    assert work is not None
    assert (work.venue, work.venue_kind, work.volume, work.issue, work.pages, work.publisher) == (
        "Flow Letters",
        kind,
        "4",
        None,
        pages,
        "Fluid Press",
    )


def test_a_repository_source_keeps_its_container_and_kind_but_names_no_publisher(tmp_path: Path) -> None:
    source = {"display_name": "arXiv (Cornell University)", "type": "repository", "host_organization_name": "Cornell University"}
    answer = work_object(doi=None, primary_location={"source": source})
    work = openalex.work_by_id(client(tmp_path, FakeTransport({"https://api.openalex.org/works/W11": [(200, answer)]})), "W11")
    assert work is not None
    assert (work.venue, work.venue_kind, work.publisher) == ("arXiv (Cornell University)", "repository", None)


def test_a_lookup_by_id_answers_the_source_work_and_none_for_an_unknown_id(tmp_path: Path) -> None:
    lookup = client(tmp_path, FakeTransport({"https://api.openalex.org/works/W11": [(200, work_object())]}))
    found = openalex.work_by_id(lookup, "W11")
    assert found is not None
    assert (found.id, found.doi) == ("W11", "10.1000/alpha")
    assert openalex.work_by_id(lookup, "W99") is None
