"""Tests of the import of PDFs that no work names, on a tiny synthetic project with fake transport and agents and no network request.

Responsibilities:
  - Check one import over a folder (a subfolder and a non-PDF file included) and a single file that reaches every
    outcome: `filed`, `pending` (no text: `OCR pending` with the commands; no DOI, a DOI of a cited paper outside the
    title block, a PDF identity `mismatch`, two PDFs of a new work, both staged, whose title-page check fails),
    `attached`, `conflict` (a work holding the found DOI and another PDF) and `created` through the staged title-page
    check
  - Check the records and files of that run: the attached work gains only its PDF; the created work's key, PDF name,
    legacy id, metadata of a first identification, checked citation label and bibliography locators; the copied PDFs;
    the report rows and the PDF source list, whose earlier rows stay; and that a second run files both PDFs
  - Check that every publication, a retry after `pdfs/` was created too, syncs the project folder once `pdfs/` and
    `reports/` exist and before its first write into the project, and that a candidate's stage is synced whole, its
    staged project's folders included, before its rename publishes it (a spy on each sync)
  - Check that a PDF that fails its preflight waits, pending with the reason, while another PDF of the import is
    created and nothing of the waiting one is written in the project, a waiting attachment retained in the intake (an
    invalid record, a target PDF name that holds other bytes or
    is a symbolic link, a source row of the work with other values, a tab in its original path, a checked year that
    gives no key), that two such PDFs both wait, that one failing again while it waits refuses the import before any
    write, and that a rerun completes an import interrupted after the PDFs, after the PDF source list, in a killed
    record write or after the records (its intake then filed; one whose PDF is gone or cannot be read, or whose intake
    cannot be read, waits, its intake publishing, while the rerun completes the other; one whose copy cannot be read
    waits while another PDF is created)
  - Check the intake: a scanned or garbled PDF waits `OCR pending` (the garbled one without a request for its DOI), its
    text recovery listed also by an import that gives only
    another PDF, and, once its text is recovered, a rerun without a PDF argument takes it from its stage, its original
    gone, and a fake title-page check sees only its staged project and names it (checks current, audit carried, source
    row); a PDF whose identification request fails is staged and waits with the reason in its state while another PDF
    is created, an import that gives only another PDF makes no identification request for it, and a rerun without a
    PDF argument, its original gone, takes it through the intake; text only on later pages stays pending (a text layer
    and a recovered entry each with its own reason); a stopped
    check stays pending with its stage, resumes on the next import that gives no PATH or gives it (as a file or inside
    a folder) while an import that gives only another PDF leaves its state unchanged without an agent call, takes the
    identity proposal through the identification into a fresh run and publishes once; a found PDF whose attachment
    waits or whose holder is gone by the publication is retained in the intake with its reason (a stage that fails
    before its rename says it is not retained, one that fails right after it that it is) and later attached from its
    snapshot without an agent call, also when given again under another path, under its original path, or taken
    through the intake, as one is whose page texts no longer match its identification; one whose attachment stopped
    before its intake was marked filed is filed under its original path when given again under another path, its
    intake then filed; a retained identified
    candidate whose holder declares a PDF is a conflict without an agent call, one killed after its selection
    identified it meets the holders of its OpenAlex id and DOI, without a request or an agent call, also a version
    selected under another title by its bound identity evidence; a work identified
    from its PDF alone is created with a quoted year, every PDF source reference rebased to its final PDF name, and
    waits without one; a PDF-only identity replayed on a forced OCR entry of a project's work, checked by the metadata
    pass and re-keyed has its evidence relocated, while one without year stays retained with that reason; an interrupted
    publication that meets a holder without PDF is never attached; a checked byline without
    transliteration stays pending without an agent call on the rerun; an import interrupted after the identification
    and page texts that change after the check of a ready or publishing candidate give a fresh run; an apply killed in
    a record replacement or interrupted after it returned is completed without one, unless the page texts changed
    while it waited; a candidate whose checks are current but whose staged work is not identified stays pending, with
    the reason of a rejected identity, and files nothing; a retained candidate whose staged project or staged `works/`
    is a symbolic link into another project waits with that reason, nothing behind the link touched, and one whose
    stage, staged record,
    run plan or state does not load (a state of another PDF included) stays pending while another PDF is created
  - Check the publication's revalidation: changed staged bytes, page texts or given bytes or a removed staged record
    make the PDF wait (one import later it is pending again, or created after a fresh run or from its snapshot), a new
    case-insensitive key, a new holder of the found DOI or of the PDF's own alias DOI change the decision, a PDF filed
    when the import began that no work declares now is pending, a persisted name that another work took meanwhile
    waits, and an interrupted publication keeps the original path of the import that staged it; of staged twins of a
    new work the published one is created and the other one is a conflict, on the next import with its holder, also
    twins of other identities that share a DOI, and of staged twins of a held work the first is attached; twins given
    together, nothing staged before, are both staged, the published one is created or attached to a work without a PDF
    and the other one is a conflict that a rerun without paths decides against that work; a ready staged candidate goes
    before a found PDF of its work, which meets the holder when given again; twins of a work whose record declares a
    PDF are both conflicts with that reason and never staged; an interrupted publication goes first among its staged
    twins, and one that meets a holder waits pending, its names kept and reserved and its copy kept, while another PDF
    of the import is created or its twin attached; a twin goes on when the winner waits; a ready candidate an import
    with PATH does not give is still decided by its publication, without an agent call
  - Check the conflicts of an attachment (a work found by DOI that stores another OpenAlex id, a PDF name another work
    declares or a file holds in other case), a new key beside a legacy id another work retains, a new PDF name beside a
    file in other case, repeated spaces of an original path in the report, a PDF that PDFium cannot read, pending in the
    script's report, a given path that does not exist and a held project lock, each refused before anything is
    written, a candidate's intake folder that is a symbolic link (to a matching state in another project, retained or
    given, or dangling) refused before it is read, both projects unchanged, and the script's one-line refusal of the
    lock without a PDF argument
  - Check that a bibliography verified by agent on page images names the work also when its PDF has no usable text

Design principles:
  - The PDFs are built once per session from page texts (the builder of test_sources_identify), and the project is
    written by `write_record` from small dictionaries, so no fixture file and no real content is versioned
  - The agents are the fake script of test_review_run: the worker submits each staged work's identified authors as the
    byline of another version, or of the published version with its title and a configured year quote, makes the
    configured identity proposal (a fixed value, or a title lookup and then the selection of the first offered row) or
    rejects the identity with the configured reason, and the checker confirms every
    position; a failing agent, also one asked for an identity without a configured answer, is `false`
  - Interruptions are failures injected into the publication of one file or the sync of one folder, as a killed
    process leaves it where a temporary file matters; a kill inside the intake is a `SystemExit`, since an `OSError` there is one PDF's failure
    and leaves it waiting; the mount table is a file of the test naming the root as local, so the locks are taken on
    any machine; a file or folder that cannot be read has mode 000 (skipped when the tests run as root)

This module does NOT:
  - Test the identification rules, the review stages, the gate or the apply themselves (their own test modules)
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import IO, Any

import pytest
import yaml
from test_common_locks import held
from test_outputs_xlsx import _pdf as _pages_pdf
from test_project_rekey import LEE, _lee, _on_images
from test_review_run import CLAUDE_REPORT, FAKE
from test_sources_identify import OPENALEX, SETTINGS, TAXONOMY, FakeApi, _pdf, _set_metadata, _work, oa_work

from llm_literature_mapping import cli, common
from llm_literature_mapping.evidence import evidence_ocr as ocr
from llm_literature_mapping.evidence import evidence_text as text
from llm_literature_mapping.project import project_checks as checks
from llm_literature_mapping.project import project_keys as keys
from llm_literature_mapping.project import project_rekey as rekey
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store
from llm_literature_mapping.review import review_apply, review_run
from llm_literature_mapping.sources import sources_http as http
from llm_literature_mapping.sources import sources_import as importer

ALPHA, BETA, GAMMA = "2020_Alpha_Network", "2021_Beta_Method", "2019_Gamma_Model"
NEW_KEY = "2023_Lin_Su_etal_Neural_Operators"
NEW_PDF = f"{NEW_KEY}_for_Fluid_Flow.pdf"
HEADER = "key\tpdf_name\tlegacy_path\tsha256\n"
BOTH = ("inbox", "elsewhere/new.pdf")  # the inbox folder, then the new work's PDF
INBOX = {  # file in the inbox folder: page texts; sorted, so the run takes them in this order
    "a_filed.pdf": ["Alpha Network by A. Smith."],
    "b_blank.pdf": [""],
    "c_no_doi.pdf": ["A Paper Without Identifier by A. Smith."],
    "d_cited.pdf": ["Delta Net by D. Ng. Abstract: we build on doi 10.1000/cited."],
    "e_mismatch.pdf": ["Epsilon Flow, an anonymous preprint, doi 10.1000/epsilon."],
    "f_attach.pdf": ["Beta Method by C. Brown, doi 10.1000/beta."],
    "g_held.pdf": ["Gamma Model for Granular Flows by G. Grey, doi 10.1000/gamma."],
    "sub/h_twin.pdf": ["Zeta Field by Z. Zane, doi 10.1000/zeta."],
    "sub/i_twin.pdf": ["Zeta Field by Z. Zane, doi 10.1000/zeta.", "Supplement."],
}
PRINTED = "Published online in March 2023"  # the year quote of the published version of the new work
ELSEWHERE = {  # file in the folder beside the inbox: page texts
    "new.pdf": ["Neural Operators for Fluid Flow\nAnnabelle Lin, Bonifacio Su and Cyprian Wu\ndoi 10.1000/new."],  # title block: title, byline, rest
    "printed.pdf": [f"Neural Operators for Fluid Flow\nAnnabelle Lin, Bonifacio Su and Cyprian Wu\n{PRINTED}. doi 10.1000/new."],  # its twin
    "scan.pdf": ["", ""],  # no text layer: its text comes from the recovery (`_recover`)
    "later.pdf": ["", "", "Text only on page three."],
    "garbled.pdf": ["BetagMethodgbygCarolgBrowngandgOthers doi 10.1000/beta."],  # spaces extracted as a letter: one long token in three
    "quiet.pdf": ["Quiet Paper on Sand Piles\nPhilippina Augustina Poe\nAbstract: sand."],  # no DOI: the review proposes one
    "wang.pdf": ["Placeholder of the page texts the cache serves."],  # the cache serves a byline in Han script (`_serve`)
    "alias.pdf": ["Granular Jets\nAdalberta Josephina Alias\ndoi 10.1000/alias."],  # an alias DOI: its work's own DOI is another
    "sequel.pdf": ["Neural Operators Revisited\nAnnabelle Lin, Bonifacio Su and Cyprian Wu\ndoi 10.1000/sequel."],  # the new work's key
    "ancient.pdf": ["Sand Clocks\nAurelia Quintina Hourglass\ndoi 10.1000/ancient."],  # a year that gives no key
}
SCANNED = ["Sand Flow in Silos\nIdabelle Ray and Maximilian Moe\ndoi 10.1000/scan.", ""]
WANG = ["Lattice Gas Flow\nAlexander Weiming Longjiang 王\ndoi 10.1000/wang."]
QUIET = {"title": "Quiet Paper on Sand Piles", "byline": "Philippina Augustina Poe"}  # looked up by its title, then its row selected
JETS = "Granular Jets in Narrow Channels"  # the title of a work whose preprint DOI is an alias: its own DOI is the journal's
REJECT = {"reason": "the title page names no identifier"}
UNREADABLE = pytest.mark.skipif(os.geteuid() == 0, reason="root reads a file or folder of mode 000")


def _answer(number: int, title: str, year: int, authors: tuple[str, ...], doi: str) -> tuple[int, dict[str, Any]]:
    return 200, oa_work(number, title, year, authors) | {"doi": f"https://doi.org/{doi}", "type": "article"}  # a journal article


ANSWERS = {
    f"{OPENALEX}/doi:10.1000/cited": _answer(7, "An Earlier Cited Paper", 2010, ("Al Old",), "10.1000/cited"),
    f"{OPENALEX}/doi:10.1000/epsilon": _answer(5, "Epsilon Flow", 2022, ("Eve Stone",), "10.1000/epsilon"),
    f"{OPENALEX}/doi:10.1000/beta": _answer(2, "Beta Method", 2021, ("Cy Brown",), "10.1000/beta"),
    f"{OPENALEX}/doi:10.1000/gamma": _answer(3, "Gamma Model for Granular Flows", 2019, ("Gil Grey",), "10.1000/gamma"),
    f"{OPENALEX}/doi:10.1000/zeta": _answer(6, "Zeta Field", 2020, ("Zoe Zane",), "10.1000/zeta"),
    f"{OPENALEX}/doi:10.1000/new": _answer(
        8, "Neural  Operators for <i>Fluid</i> Flow", 2023, ("Annabelle Lin", "Bonifacio Su", "Cyprian Wu"), "10.1000/new"
    ),
    f"{OPENALEX}/doi:10.1000/scan": _answer(11, "Sand Flow in Silos", 2024, ("Idabelle Ray", "Maximilian Moe"), "10.1000/scan"),
    f"{OPENALEX}/doi:10.1000/quiet": _answer(12, "Quiet Paper on Sand Piles", 2022, ("Philippina Augustina Poe",), "10.1000/quiet"),
    f"{OPENALEX}?per_page=5&search=Quiet+Paper+on+Sand+Piles": (
        200,
        {"results": [_answer(12, "Quiet Paper on Sand Piles", 2022, ("Philippina Augustina Poe",), "10.1000/quiet")[1]]},
    ),
    f"{OPENALEX}/doi:10.1000/wang": _answer(13, "Lattice Gas Flow", 2023, ("Alexander Weiming Longjiang 王",), "10.1000/wang"),
    f"{OPENALEX}/doi:10.1000/alias": _answer(14, "Granular Jets", 2024, ("Adalberta Josephina Alias",), "10.1000/canonical"),
    f"{OPENALEX}/doi:10.1000/canonical": _answer(14, "Granular Jets", 2024, ("Adalberta Josephina Alias",), "10.1000/canonical"),
    f"{OPENALEX}/doi:10.1000/sequel": _answer(
        15, "Neural Operators Revisited", 2023, ("Annabelle Lin", "Bonifacio Su", "Cyprian Wu"), "10.1000/sequel"
    ),
    f"{OPENALEX}/doi:10.1000/ancient": _answer(16, "Sand Clocks", 999, ("Aurelia Quintina Hourglass",), "10.1000/ancient"),
    f"{OPENALEX}/doi:10.48550/arxiv.2401.00017": _answer(17, JETS, 2024, ("Adalberta Josephina Alias",), "10.1000/journal"),  # its preprint
    f"{OPENALEX}/doi:10.1000/journal": _answer(17, JETS, 2024, ("Adalberta Josephina Alias",), "10.1000/journal"),
    f"{OPENALEX}/doi:10.1000/drums": _answer(18, "Avalanches in Rotating Drums", 2023, ("Ottokar Wenzeslaus Drummond",), "10.1000/drums"),
}


class Agents:
    """The injected launcher: answers the worker and checker tasks of a title-page group from its files with the fake script."""

    def __init__(self, folder: Path, identity: Mapping[str, Any] | None = None, published: Mapping[str, str] | None = None) -> None:
        """Keep the fake's folder, the worker's identity answer and the year quote of each staged work it reads as the published version.

        The identity answer is a fixed proposal value (`value`) or one by work key (`values`), a title and byline to look up
        and then select by (`_identity`), or a rejection with a reason; without one an identity call fails.
        """
        self.folder, self.identity, self.published = folder, identity, published or {}
        self.calls: list[tuple[Path, str]] = []  # the group folder and the stage of each call

    def _identity(self, key: str, candidates: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        """Return the configured value, else a lookup of the configured title and, once rows are offered, the first row's selection."""
        assert self.identity is not None
        if "value" in self.identity or "values" in self.identity:
            return dict(self.identity["value"] if "value" in self.identity else self.identity["values"][key])
        if not candidates:
            return self._quoted("lookup", lookup="title", title=self.identity["title"])
        return self._quoted("select", candidate=candidates[0]["selector"], byline=self.identity["byline"])

    def _quoted(self, branch: str, *, byline: str | None = None, **value: str) -> dict[str, Any]:
        """Return the identity value of the branch with the configured title, and byline when given, quoted on page 1."""
        assert self.identity is not None
        quotes = {"title_quote": self.identity["title"]} | ({"byline_quote": byline} if byline else {})
        return {"branch": branch, **value} | {name: {"page": 1, "place": "Title page", "quote": quote} for name, quote in quotes.items()}

    def _worker(self, group: Path) -> dict[str, Any] | None:
        """Return the worker's answer, None for a group with an identity item but no identity answer to give."""
        candidates: dict[str, list[dict[str, Any]]] = {}
        for manifest in store.read_yaml(group / "manifest.yaml"):
            for item in manifest["items"]:
                if item["kind"] == "metadata":
                    authors = item["value"]["authors"]
                    names = [{"family": name.split()[-1], "given": " ".join(name.split()[:-1]) or None} for name in authors]
                    byline = " and ".join([", ".join(authors[:-1]), authors[-1]] if len(authors) > 1 else authors)
                    value = {"version": "other", "names": names, "title": item["value"]["title"], "year": item["value"]["year"]}
                    if (dated := self.published.get(manifest["key"])) is not None:  # the printed title and year, each with its quote
                        title = {"page": 1, "place": "Title", "quote": value["title"]}
                        value |= {"version": "published", "title_quote": title, "year_quote": {"page": 1, "place": "Title page", "quote": dated}}
                    found = {
                        "item": item["id"],
                        "action": "correct",
                        "value": value | {"byline_quote": {"page": 1, "place": "Title page", "quote": byline}},
                    }
                elif self.identity is not None and "reason" in self.identity:
                    found = {"item": item["id"], "action": "reject", "reason": self.identity["reason"]}
                elif self.identity is not None:
                    found = {"item": item["id"], "action": "propose_identity", "value": self._identity(manifest["key"], item["value"]["candidates"])}
                else:
                    return None
                candidates.setdefault(manifest["key"], []).append(found)
        return {"candidates": candidates}

    @staticmethod
    def _checker(group: Path) -> dict[str, Any]:
        positions = store.read_yaml(group / "checker.task.yaml")["positions"]
        verdicts = [{"work": entry["work"], "item": entry["item"], "ref": entry["ref"], "verdict": "ok", "reason": "holds"} for entry in positions]
        return {"verdicts": verdicts, "completeness": []}

    def __call__(self, argv: Sequence[str], cwd: Path, stdin: IO[bytes] | int, stdout: IO[bytes], stderr: IO[bytes]) -> subprocess.Popen[bytes]:
        """Record the call, write the spec of its answer and start the fake script with the CLI's argv in a new session."""
        if isinstance(stdin, int):
            prompt = argv[-1]
        else:
            prompt = stdin.read().decode("utf-8")
            stdin.seek(0)
        found = re.search(r"(\w+)\.task\.yaml", prompt)
        assert found is not None
        self.calls.append((cwd, found[1]))
        answer = self._worker(cwd) if found[1] == "worker" else self._checker(cwd)
        if answer is None:
            return failing(argv, cwd, stdin, stdout, stderr)
        spec = {
            "message": yaml.safe_dump(answer, sort_keys=False, allow_unicode=True),
            "sleep": 0,
            "exit": 0,
            "claude": CLAUDE_REPORT,
            "folder": False,
        }
        path = self.folder / f"call-{len(self.calls)}-{cwd.parent.parent.name[:8]}.json"
        path.write_text(json.dumps(spec), encoding="utf-8")
        return subprocess.Popen(  # noqa: S603 - the test's own fake script
            [sys.executable, str(self.folder / "fake.py"), str(path), *argv],
            cwd=cwd,
            stdin=stdin,
            stdout=stdout,
            stderr=stderr,
            start_new_session=True,
        )


def failing(argv: Sequence[str], cwd: Path, stdin: IO[bytes] | int, stdout: IO[bytes], stderr: IO[bytes]) -> subprocess.Popen[bytes]:  # noqa: ARG001 - the launcher protocol
    """Start an agent call that fails at once."""
    return subprocess.Popen(["false"], cwd=cwd, stdin=stdin, stdout=stdout, stderr=stderr, start_new_session=True)  # noqa: S607 - coreutils


@pytest.fixture(scope="session")
def pdfs() -> dict[str, bytes]:
    """Return the bytes of every PDF beside the project by its path there (`inbox/...` and `elsewhere/...`)."""
    return {f"inbox/{name}": _pdf(pages) for name, pages in INBOX.items()} | {f"elsewhere/{name}": _pdf(pages) for name, pages in ELSEWHERE.items()}


@pytest.fixture(autouse=True)
def local_mounts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the mount table at a file of the test naming the root as ext4, so the locks are taken on any machine."""
    mounts = tmp_path / "mounts"
    mounts.write_text("rootfs / ext4 rw 0 0\n", encoding="utf-8")
    monkeypatch.setattr(common.locks, "MOUNTS", mounts)


@pytest.fixture
def project(tmp_path: Path, pdfs: dict[str, bytes]) -> Path:
    """Return a project of three works with a PDF source list, an inbox folder, a folder of other PDFs, a cache folder and the fake.

    Alpha files the first inbox PDF; Beta holds OpenAlex id W2 and no PDF; Gamma holds the DOI of W3 and another PDF.
    """
    folder = tmp_path / "project"
    for name in ("taxonomy", "works", "resources", "pdfs", "reports"):
        (folder / name).mkdir(parents=True)
    for name in ("cache/pages", "inbox/sub", "elsewhere", "fake"):
        (tmp_path / name).mkdir(parents=True)
    (tmp_path / "fake" / "fake.py").write_text(FAKE, encoding="utf-8")
    store.write_record(folder / "project.yaml", schema.ProjectSettings.model_validate(SETTINGS))
    for name in TAXONOMY:
        (folder / "taxonomy" / f"{name}.yaml").write_text("[]\n", encoding="utf-8")
    for name, data in pdfs.items():
        (tmp_path / name).write_bytes(data)
    (tmp_path / "inbox" / "notes.txt").write_text("not a PDF\n", encoding="utf-8")
    filed = hashlib.sha256(pdfs["inbox/a_filed.pdf"]).hexdigest()
    works = [
        _work(ALPHA, "Alpha Network", pdf=filed),
        _work(BETA, "Beta Method") | {"metadata": {"title": "Beta Method", "citation_label": "Brown (2021)", "openalex_id": "W2"}},
        _work(GAMMA, "Gamma Model for Granular Flows", doi="10.1000/GAMMA", pdf="b" * 64),
    ]
    for work in works:
        store.write_record(folder / "works" / f"{work['key']}.yaml", schema.Work.model_validate(work))
    (folder / "reports" / "pdf_sources.tsv").write_text(f"{HEADER}{ALPHA}\t{ALPHA}.pdf\tlegacy/alpha.pdf\t{filed}\n", encoding="utf-8")
    return folder


def _state(project: Path, *, report: bool = True) -> dict[str, bytes]:
    """Return the bytes of every file of the project by its path, but of the lock file that every run creates and keeps."""
    found = {path.relative_to(project).as_posix(): path.read_bytes() for path in project.rglob("*") if path.is_file() and path.name != ".review.lock"}
    return found if report else {name: data for name, data in found.items() if name != "reports/import.md"}


def _run(
    project: Path, *paths: str | Path, launcher: review_run.Launcher | None = None, transport: http.Transport | None = None
) -> importer.ImportReport:
    """Import the given paths with the fake agents and API: a string beside the project, a `Path` as given; none retries the intake."""
    given = [path if isinstance(path, Path) else project.parent / path for path in paths]
    agents = launcher or Agents(project.parent / "fake")
    return importer.import_pdfs(project, given, project.parent / "cache", env={}, transport=transport or FakeApi(ANSWERS), launcher=agents)


def _interrupted(project: Path, failing_path: str, *paths: str | Path, killed: bool = False) -> None:
    """Run an import that fails when it publishes the project file; a killed write leaves half its temporary file."""
    publish = common.files.replace_text

    def fail(path: Path, text: str, *, temporary: Path | None = None) -> None:
        if path == project / failing_path:
            if killed:
                (temporary or path.parent / "tmp_killed.tmp").write_text(text[: len(text) // 2], encoding="utf-8")
            msg = "injected failure"
            raise OSError(msg)
        publish(path, text, temporary=temporary)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(common.files, "replace_text", fail)
        with pytest.raises(OSError, match="injected failure"):
            _run(project, *paths)


def _during(monkeypatch: pytest.MonkeyPatch, project: Path, change: Callable[[Path], None]) -> None:
    """Make the change just before the publication takes the project lock, after every agent call of the import."""
    publish = importer._publish

    def changed(*arguments: Any) -> importer.ImportReport:  # noqa: ANN401 - the publication's arguments
        change(project)
        return publish(*arguments)

    monkeypatch.setattr(importer, "_publish", changed)


def _sha(project: Path, path: str) -> str:
    return hashlib.sha256((project.parent / path).read_bytes()).hexdigest()


def _candidate(project: Path, path: str) -> Path:
    """Return the intake folder of a PDF beside the project."""
    return importer._namespace(project, project.parent / "cache") / _sha(project, path)


def _intake(project: Path, path: str) -> tuple[dict[str, Any], schema.Work]:
    """Return the intake state and the staged work of a PDF beside the project."""
    folder = _candidate(project, path)
    state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
    return state, store.load_project(folder / "project").works[f"nd_intake_{state['sha256']}"]


def _serve(project: Path, path: str, pages: list[str], extractor: str = text.TEXT_LAYER) -> None:
    """Write the page-text cache entry of a PDF beside the project, as the extraction or the recovery publishes it."""
    sha256 = _sha(project, path)
    record = {"sha256": sha256, "extractor": extractor, "pages_sha256": text._pages_sha256(pages), "pages": pages}
    (project.parent / "cache" / "pages" / f"{sha256}.json").write_text(json.dumps(record), encoding="utf-8")


def _current(project: Path, work: schema.Work) -> bool:
    """Return whether the four bibliographic checks of the work are current against its filed PDF's page texts."""
    assert work.metadata.pdf is not None
    binding = checks.binding(text.load_page_texts(project / "pdfs" / work.metadata.pdf.name, project.parent / "cache" / "pages"))
    return all(checks.is_checked(work, path, binding) for path in schema.BIBLIOGRAPHIC_PATHS)


def test_an_import_reaches_every_outcome_writes_the_records_files_and_lists_and_a_second_run_files_them(
    project: Path, pdfs: dict[str, bytes]
) -> None:
    before = store.load_project(project).works
    report = _run(project, *BOTH)
    inbox, new = (project.parent / "inbox").as_posix(), (project.parent / "elsewhere" / "new.pdf").as_posix()
    outcomes = {result.source: (result.outcome, result.key, result.pdf_name) for result in report.pdfs}
    assert outcomes == {
        f"{inbox}/a_filed.pdf": ("filed", ALPHA, f"{ALPHA}.pdf"),
        f"{inbox}/b_blank.pdf": ("pending", None, None),
        f"{inbox}/c_no_doi.pdf": ("pending", None, None),
        f"{inbox}/d_cited.pdf": ("pending", None, None),
        f"{inbox}/e_mismatch.pdf": ("pending", None, None),
        f"{inbox}/f_attach.pdf": ("attached", BETA, f"{BETA}.pdf"),
        f"{inbox}/g_held.pdf": ("conflict", GAMMA, None),
        f"{inbox}/sub/h_twin.pdf": ("pending", None, None),  # twins of a new work, both staged
        f"{inbox}/sub/i_twin.pdf": ("pending", None, None),
        new: ("created", NEW_KEY, NEW_PDF),
    }
    assert [result.source for result in report.pdfs] == list(outcomes)  # input order: the folder sorted, then the file
    reasons = {result.source.rpartition("/")[2]: result.reason for result in report.pdfs}
    assert reasons["b_blank.pdf"] == "OCR pending"
    assert reasons["c_no_doi.pdf"].startswith("not identified: no DOI and no title; title-page check stopped (g001): ")
    assert reasons["d_cited.pdf"].startswith("not identified: no DOI and no title; ")
    assert reasons["e_mismatch.pdf"].startswith("not identified: identity not evidenced: mismatch; ")
    assert reasons["g_held.pdf"] == f"work {GAMMA} holds the PDF {GAMMA}.pdf"
    assert all(reasons[twin].startswith("title-page check ") for twin in ("h_twin.pdf", "i_twin.pdf"))  # their page prints Z. Zane, not Zoe Zane
    works = store.load_project(project).works
    pdf = works[BETA].metadata.pdf
    assert works[BETA].model_copy(update={"metadata": works[BETA].metadata.model_copy(update={"pdf": None})}) == before[BETA]  # only the PDF
    assert pdf == schema.PdfFile(name=f"{BETA}.pdf", sha256=hashlib.sha256(pdfs["inbox/f_attach.pdf"]).hexdigest())
    assert (works[ALPHA], works[GAMMA]) == (before[ALPHA], before[GAMMA])
    created = works[NEW_KEY]
    metadata = created.metadata
    assert (created.legacy_id, created.classification.core, created.display.title) == (NEW_KEY, False, "Neural Operators for Fluid Flow")
    assert (metadata.title, metadata.authors, metadata.year, metadata.doi, metadata.openalex_id) == (
        "Neural Operators for Fluid Flow",  # cleaned: whitespace and markup
        ["Annabelle Lin", "Bonifacio Su", "Cyprian Wu"],
        2023,
        "10.1000/new",
        "W8",
    )
    assert (metadata.identified_from, metadata.pdf) == (
        schema.SourceRef(artifact="openalex", ref="W8"),
        schema.PdfFile(name=NEW_PDF, sha256=hashlib.sha256(pdfs["elsewhere/new.pdf"]).hexdigest()),
    )
    assert metadata.bibliography is not None
    assert (metadata.citation_label, metadata.bibliography.byline.source) == ("Lin, Su et al. (2023)", schema.SourceRef(artifact="pdf", ref=NEW_PDF))
    assert _current(project, created)
    assert sorted(path.name for path in (project / "pdfs").iterdir()) == sorted([f"{BETA}.pdf", NEW_PDF])
    copied = ((project / "pdfs" / NEW_PDF).read_bytes(), (project / "pdfs" / f"{BETA}.pdf").read_bytes())
    assert copied == (pdfs["elsewhere/new.pdf"], pdfs["inbox/f_attach.pdf"])
    rows = (project / "reports" / "pdf_sources.tsv").read_text(encoding="utf-8").splitlines(keepends=True)
    assert rows[:2] == [HEADER, f"{ALPHA}\t{ALPHA}.pdf\tlegacy/alpha.pdf\t{hashlib.sha256(pdfs['inbox/a_filed.pdf']).hexdigest()}\n"]
    assert rows[2:] == [f"{BETA}\t{BETA}.pdf\t{inbox}/f_attach.pdf\t{pdf.sha256}\n", f"{NEW_KEY}\t{NEW_PDF}\t{new}\t{metadata.pdf.sha256}\n"]
    rendered = report.path.read_text(encoding="utf-8")
    assert report.path == project / "reports" / "import.md"
    assert f"| `'{new}'` | created | {NEW_KEY} | {NEW_PDF} |  |" in rendered  # an original path as a literal
    assert f"| `'{inbox}/b_blank.pdf'` | pending |  |  | OCR pending |" in rendered
    assert "| conflict | 1 |" in rendered
    assert f"--cache {project.parent / 'cache' / 'pages'} {_candidate(project, 'inbox/b_blank.pdf')}/project/pdfs/nd_intake_" in rendered
    state = _state(project, report=False)
    again = {result.source: (result.outcome, result.reason) for result in _run(project, *BOTH).pdfs}
    assert (again[f"{inbox}/f_attach.pdf"][0], again[new][0]) == ("filed", "filed")
    assert again[f"{inbox}/c_no_doi.pdf"] == ("pending", reasons["c_no_doi.pdf"])  # the stopped check fails the same way again
    assert _state(project, report=False) == state


PREFLIGHT = {  # the failure of one PDF in the publication's checks: part of its reason
    "invalid-record": "invalid project records",
    "existing-pdf": "exists with other bytes and is never overwritten",
    "linked-pdf": "exists and is not this publication's copy",
    "other-source-row": "holds other values than this import gives",
    "tab-in-path": "holds a tab or line break",
    "no-name": "year must be None or an integer from 1000 to 9999, got 999",
}


@pytest.mark.parametrize("failure", list(PREFLIGHT))
def test_a_pdf_that_fails_its_preflight_waits(project: Path, monkeypatch: pytest.MonkeyPatch, pdfs: dict[str, bytes], failure: str) -> None:
    waits, validate = "inbox/f_attach.pdf", store.validate_records

    def refuse(*records: Any) -> None:  # noqa: ANN401 - settings, taxonomy, works, resources
        works = records[2]
        assert isinstance(works, Mapping)
        if BETA in works and works[BETA].metadata.pdf is not None:  # the attached work's record, checked alone
            msg = "invalid project records"
            raise ValueError(msg)
        validate(*records)

    if failure == "invalid-record":
        monkeypatch.setattr(store, "validate_records", refuse)
    elif failure == "existing-pdf":
        (project / "pdfs" / f"{BETA}.pdf").write_bytes(b"a stray file of the attached work's PDF name")
    elif failure == "linked-pdf":  # the very PDF, but through a symbolic link
        (project / "pdfs" / f"{BETA}.pdf").symlink_to(project.parent / "inbox" / "f_attach.pdf")
    elif failure == "other-source-row":  # a row of the attached work with another original path
        with (project / "reports" / "pdf_sources.tsv").open("a", encoding="utf-8") as sources:
            sources.write(f"{BETA}\t{BETA}.pdf\tlegacy/beta.pdf\t{'0' * 64}\n")
    elif failure == "tab-in-path":  # refused before its identification and staging
        waits = "elsewhere/f\tattach.pdf"
        (project.parent / waits).write_bytes(pdfs["inbox/f_attach.pdf"])
    else:  # a work whose checked year 999 gives no key
        waits = "elsewhere/ancient.pdf"
    before = _state(project, report=False)
    waiting, created = _run(project, waits, "elsewhere/new.pdf").pdfs
    assert (waiting.outcome, waiting.key, created.outcome, created.key) == ("pending", None, "created", NEW_KEY)
    assert PREFLIGHT[failure] in waiting.reason
    after = _state(project, report=False)
    assert {name for name in before.keys() | after.keys() if before.get(name) != after.get(name)} == {
        f"works/{NEW_KEY}.yaml",
        f"pdfs/{NEW_PDF}",
        "reports/pdf_sources.tsv",
    }
    added = after["reports/pdf_sources.tsv"].decode().removeprefix(before["reports/pdf_sources.tsv"].decode())
    assert (added.split("\t")[0], added.count("\n")) == (NEW_KEY, 1)  # the new work's row alone
    retained = failure not in {"tab-in-path", "no-name"}  # a waiting attachment is retained in the intake; a path refused before never staged
    assert _candidate(project, "inbox/f_attach.pdf").exists() is retained


@pytest.mark.parametrize(
    ("failing_path", "killed"),
    [("reports/pdf_sources.tsv", False), (f"works/{BETA}.yaml", False), (f"works/{NEW_KEY}.yaml", True), ("reports/import.md", False)],
    ids=["after-the-pdfs", "after-the-source-list", "killed-in-a-record-write", "after-the-records"],
)
def test_a_rerun_completes_an_import_that_failed_after_a_publication(project: Path, failing_path: str, killed: bool) -> None:  # noqa: FBT001 - a parameter
    given = ("inbox/f_attach.pdf", "elsewhere/new.pdf")
    twin = shutil.copytree(project, project.parent / "twin")
    _run(twin, *given)  # the same import, not interrupted
    _interrupted(project, failing_path, *given, killed=killed)
    assert sorted(path.name for path in (project / "pdfs").iterdir()) == sorted([f"{BETA}.pdf", NEW_PDF])  # published before the failure
    state = _intake(project, "elsewhere/new.pdf")[0]
    assert (state["stage"], state["reason"], state["run"], state["key"], state["pdf_name"]) == ("publishing", "", 1, NEW_KEY, NEW_PDF)
    _run(project, *given)
    assert _state(project, report=False) == _state(twin, report=False)  # a killed write's temporary file removed
    assert _intake(project, "elsewhere/new.pdf")[0]["stage"] == "filed"


@pytest.mark.parametrize("damage", ["gone", pytest.param("unreadable-pdf", marks=UNREADABLE), pytest.param("unreadable-intake", marks=UNREADABLE)])
def test_an_interrupted_publication_whose_pdf_or_intake_is_damaged_by_now_waits_and_stays_publishing(project: Path, damage: str) -> None:
    _interrupted(project, "reports/import.md", "elsewhere/new.pdf", "elsewhere/alias.pdf")  # both records written
    pdf, folder = project / "pdfs" / NEW_PDF, _candidate(project, "elsewhere/new.pdf")
    starts = {  # the start of the waiting PDF's reason
        "gone": f"its interrupted publication has no regular file {pdf} with the staged bytes; its intake stays publishing",
        "unreadable-pdf": f"its interrupted publication has a file {pdf} that cannot be read: ",
        "unreadable-intake": "its intake state does not load: ",
    }
    damaged = {"unreadable-pdf": pdf, "unreadable-intake": folder}.get(damage)
    if damaged is None:
        pdf.unlink()
    else:  # mode 000 while the import runs
        damaged.chmod(0)
    waiting, other = _run(project, "elsewhere/new.pdf", "elsewhere/alias.pdf").pdfs
    if damaged is not None:
        damaged.chmod(0o755)
    assert (waiting.outcome, waiting.key, other.outcome) == ("pending", None, "filed")  # the rerun completes the other one
    assert waiting.reason.startswith(starts[damage])
    assert waiting.reason.endswith("; its intake stays publishing") is (damage != "unreadable-intake")
    assert (_intake(project, "elsewhere/new.pdf")[0]["stage"], _intake(project, "elsewhere/alias.pdf")[0]["stage"]) == ("publishing", "filed")


@UNREADABLE
def test_an_interrupted_publication_whose_copy_cannot_be_read_waits_while_another_pdf_is_created(project: Path) -> None:
    _interrupted(project, "reports/pdf_sources.tsv", "elsewhere/new.pdf")  # its names persisted and its PDF copied
    copy = project / "pdfs" / NEW_PDF
    copy.chmod(0)
    waiting, created = _run(project, "elsewhere/new.pdf", "elsewhere/alias.pdf").pdfs
    copy.chmod(0o644)
    assert (waiting.outcome, waiting.key, created.outcome) == ("pending", None, "created")
    assert waiting.reason.startswith(f"{copy} cannot be read: ")
    assert copy.read_bytes() == (project.parent / "elsewhere" / "new.pdf").read_bytes()  # kept, never overwritten
    state = _intake(project, "elsewhere/new.pdf")[0]
    assert (state["stage"], state["reason"], state["key"], state["pdf_name"]) == ("pending", waiting.reason, NEW_KEY, NEW_PDF)
    assert set(store.load_project(project).works) == {ALPHA, BETA, GAMMA, created.key}


def test_a_scanned_pdf_waits_for_its_text_recovery_then_a_rerun_without_paths_names_it_once(project: Path) -> None:
    first = _run(project, "elsewhere/scan.pdf")
    (result,) = first.pdfs
    assert (result.outcome, result.reason) == ("pending", "OCR pending")
    folder, cache, original = _candidate(project, "elsewhere/scan.pdf"), project.parent / "cache", project.parent / "elsewhere" / "scan.pdf"
    staged = folder / "project" / "pdfs" / f"nd_intake_{result.sha256}.pdf"
    rendered = (project / "reports" / "import.md").read_text(encoding="utf-8")
    assert f"llm-literature-mapping review recover-texts --cache {cache / 'pages'} {staged}\n" in rendered
    assert f"llm-literature-mapping import --project {project} --cache {cache}\n" in rendered  # names no PDF
    assert staged.read_bytes() == original.read_bytes()  # the snapshot; the input stays
    other = _run(project, "inbox/f_attach.pdf")  # another PDF only: the scanned one is not advanced, its text recovery still listed
    attached, waiting = other.pdfs
    assert (attached.outcome, waiting.reason, other.commands) == ("attached", f"OCR pending; {importer._UNGIVEN}", first.commands)
    _serve(project, "elsewhere/scan.pdf", SCANNED, ocr.EXTRACTOR)  # what the recovery in a Slurm job step publishes
    original.unlink()  # the snapshot suffices
    agents = Agents(project.parent / "fake")
    (result,) = _run(project, launcher=agents).pdfs
    key, name = "2024_Ray_Moe_Sand_Flow", "2024_Ray_Moe_Sand_Flow_in_Silos.pdf"
    assert (result.source, result.outcome, result.key, result.pdf_name) == (original.as_posix(), "created", key, name)
    assert {(group.parent, stage) for group, stage in agents.calls} == {(folder / "runs" / "r1", "worker"), (folder / "runs" / "r1", "checker")}
    assert [entry["key"] for entry in store.read_yaml(folder / "runs" / "r1" / "g001" / "manifest.yaml")] == [f"nd_intake_{result.sha256}"]
    work, stage = store.load_project(project).works[key], store.load_project(folder / "project").works[f"nd_intake_{result.sha256}"]
    assert (work.legacy_id, work.metadata.citation_label, work.metadata.authors) == (key, "Ray, Moe (2024)", ["Idabelle Ray", "Maximilian Moe"])
    assert (work.checks, work.audit) == (stage.checks, stage.audit)  # carried verbatim
    assert _current(project, work)
    row = f"{key}\t{name}\t{original.as_posix()}\t{result.sha256}\n"
    assert (project / "reports" / "pdf_sources.tsv").read_text(encoding="utf-8").endswith(row)
    assert _run(project, launcher=agents).pdfs == ()  # a filed candidate is no longer taken up
    assert (json.loads((folder / "state.json").read_text(encoding="utf-8"))["stage"], len(agents.calls)) == ("filed", 2)


def test_a_failed_identification_request_stages_the_pdf_and_a_rerun_without_paths_takes_it_through_the_intake(project: Path) -> None:
    api = FakeApi(ANSWERS)

    def offline(url: str) -> tuple[int, bytes]:  # every request of the new work's DOI fails in this import, as without network
        if url == f"{OPENALEX}/doi:10.1000/new":
            msg = "injected network failure"
            raise OSError(msg)
        return api(url)

    waiting, created = _run(project, "elsewhere/new.pdf", "elsewhere/alias.pdf", transport=offline).pdfs
    assert (waiting.outcome, waiting.key, created.outcome) == ("pending", None, "created")
    assert f"{OPENALEX}/doi:10.1000/new: OSError: injected network failure" in waiting.reason
    state, work = _intake(project, "elsewhere/new.pdf")  # staged unidentified: its intake retried the identification
    assert (state["stage"], state["reason"], work.metadata.identified_from) == ("pending", waiting.reason, None)
    original = project.parent / "elsewhere" / "new.pdf"
    original.unlink()  # the snapshot suffices
    spy, requested = FakeApi(ANSWERS), f"{OPENALEX}/doi:10.1000/new"
    attached, ungiven = _run(project, "inbox/f_attach.pdf", transport=spy).pdfs  # another PDF only: no request for the retained one
    assert (attached.outcome, ungiven.outcome, f"{OPENALEX}/doi:10.1000/beta" in spy.calls) == ("attached", "pending", True)
    assert requested not in spy.calls
    (result,) = _run(project, transport=spy).pdfs  # the fake API answers every request now
    assert (result.source, result.outcome, result.key, result.pdf_name) == (original.as_posix(), "created", NEW_KEY, NEW_PDF)
    assert requested in spy.calls  # once it is advanced


@pytest.mark.parametrize(
    ("extractor", "reason"),
    [
        (text.TEXT_LAYER, "no text on the first pages; the text recovery serves only PDFs without a usable text layer"),
        (ocr.EXTRACTOR, "no text on the first pages after the text recovery"),  # a recovered entry: no recovery listed again
    ],
    ids=["text-layer", "recovered"],
)
def test_text_only_on_later_pages_stays_pending_without_a_check(project: Path, extractor: str, reason: str) -> None:
    _serve(project, "elsewhere/later.pdf", ELSEWHERE["later.pdf"], extractor)
    (result,) = _run(project, "elsewhere/later.pdf", launcher=failing).pdfs
    assert (result.outcome, result.reason) == ("pending", reason)
    assert "## Text recovery" not in (project / "reports" / "import.md").read_text(encoding="utf-8")
    assert not (_candidate(project, "elsewhere/later.pdf") / "runs").exists()


def test_a_garbled_text_layer_waits_for_its_text_recovery_and_its_doi_is_never_requested(project: Path) -> None:
    spy = FakeApi(ANSWERS)
    (result,) = _run(project, "elsewhere/garbled.pdf", launcher=failing, transport=spy).pdfs
    assert (result.outcome, result.reason) == ("pending", "OCR pending")
    staged = _candidate(project, "elsewhere/garbled.pdf") / "project" / "pdfs" / f"nd_intake_{result.sha256}.pdf"
    cache = project.parent / "cache"
    rendered = (project / "reports" / "import.md").read_text(encoding="utf-8")
    assert f"llm-literature-mapping review recover-texts --cache {cache / 'pages'} {staged}\n" in rendered
    assert f"{OPENALEX}/doi:10.1000/beta" not in spy.calls


def test_a_stopped_check_stays_pending_and_a_later_import_takes_the_identity_proposal_into_a_fresh_run(project: Path) -> None:
    before = set(store.load_project(project).works)
    (result,) = _run(project, "elsewhere/quiet.pdf", launcher=failing).pdfs
    assert (result.outcome, result.reason.split(" (g001)")[0]) == ("pending", "not identified: no DOI and no title; title-page check stopped")
    state, work = _intake(project, "elsewhere/quiet.pdf")
    assert (state["source"], state["stage"], work.metadata.identified_from) == (
        (project.parent / "elsewhere" / "quiet.pdf").as_posix(),
        "pending",
        None,
    )
    assert set(store.load_project(project).works) == before
    agents = Agents(project.parent / "fake", identity=QUIET)
    (result,) = _run(project, "elsewhere/quiet.pdf", launcher=agents).pdfs
    assert (result.outcome, result.key) == ("created", "2022_Poe_Quiet_Paper")
    folder = _candidate(project, "elsewhere/quiet.pdf") / "runs"  # r1 looks its title up, r2 selects the pinned row, r3 checks the work
    assert [(group.parent.name, stage) for group, stage in agents.calls] == [
        (run, stage) for run in ("r1", "r2", "r3") for stage in ("worker", "checker")
    ]
    work = store.load_project(project).works["2022_Poe_Quiet_Paper"]
    assert (work.metadata.doi, work.metadata.identified_from, _current(project, work)) == (
        "10.1000/quiet",
        schema.SourceRef(artifact="openalex", ref="W12"),
        True,
    )
    assert sorted(path.name for path in folder.iterdir()) == ["r1", "r2", "r3"]
    assert [result.outcome for result in _run(project, "elsewhere/quiet.pdf", launcher=agents).pdfs] == ["filed"]
    assert set(store.load_project(project).works) == before | {"2022_Poe_Quiet_Paper"}


def _killed_after_its_proposal(project: Path, path: str, agents: Agents, branch: str = "lookup") -> None:
    """Run an import of the PDF that is killed once an identification applied an identity proposal of the branch to the staged work."""
    identify_works = importer.identify.identify_works

    def interrupted(*arguments: Any, **options: Any) -> Any:  # noqa: ANN401 - the identification's arguments and report
        report = identify_works(*arguments, **options)
        if any(entry.proposal["branch"] == branch for entry in (options.get("proposals") or {}).values()):  # the intake state not yet written
            msg = "injected kill"
            raise SystemExit(msg)
        return report

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(importer.identify, "identify_works", interrupted)
        with pytest.raises(SystemExit, match="injected kill"):
            _run(project, path, launcher=agents)


def test_an_import_interrupted_after_the_identification_gives_a_fresh_run_on_the_next_import(project: Path) -> None:
    agents = Agents(project.parent / "fake", identity=QUIET)
    _killed_after_its_proposal(project, "elsewhere/quiet.pdf", agents)  # its lookup pinned the rows
    (result,) = _run(project, "elsewhere/quiet.pdf", launcher=agents).pdfs
    assert (result.outcome, result.key) == ("created", "2022_Poe_Quiet_Paper")  # its consumed lookup runs no route: r2 selects, r3 checks
    assert [(group.parent.name, stage) for group, stage in agents.calls] == [
        (run, stage) for run in ("r1", "r2", "r3") for stage in ("worker", "checker")
    ]
    assert "10.1000/quiet" in _intake(project, "elsewhere/quiet.pdf")[0]["dois"]


def test_a_candidate_killed_after_its_selection_identified_it_meets_the_holders_of_its_identity(project: Path) -> None:
    _killed_after_its_proposal(project, "elsewhere/quiet.pdf", Agents(project.parent / "fake", identity=QUIET), "select")
    for key, holds in (("2022_Quiet", {"doi": "10.1000/QUIET"}), ("2022_Sand_Piles", {"openalex_id": "W12"})):  # its DOI and its id
        data = _work(key, "Quiet Paper on Sand Piles")
        data["metadata"] |= holds
        store.write_record(project / "works" / f"{key}.yaml", schema.Work.model_validate(data))
    api, agents = FakeApi(ANSWERS), Agents(project.parent / "fake")
    (result,) = _run(project, launcher=agents, transport=api).pdfs  # a found PDF: the identity its staged record holds
    assert (result.outcome, result.key, result.reason) == ("conflict", None, "work W12 is held by the works 2022_Quiet, 2022_Sand_Piles")
    assert (api.calls, agents.calls) == ([], [])


def test_a_candidate_killed_after_a_changed_title_selection_is_retained_by_its_identity_evidence(project: Path) -> None:
    page = "Drum Flow Notes\nOttokar Wenzeslaus Drummond\ndoi: 10.1000/drums\nAbstract: drums."  # W18's version under another title
    (project.parent / "elsewhere" / "drums.pdf").write_bytes(_pdf([page]))
    quotes = {"identifier_quote": "doi: 10.1000/drums", "byline_quote": "Ottokar Wenzeslaus Drummond"}
    value = {"branch": "select", "candidate": "W18", "identifier": "10.1000/drums"} | {
        name: {"page": 1, "place": "Title page", "quote": quote} for name, quote in quotes.items()
    }
    _killed_after_its_proposal(project, "elsewhere/drums.pdf", Agents(project.parent / "fake", identity={"value": value}), "select")
    for key, holds in (("2023_Avalanches", {"openalex_id": "W18"}), ("2023_Drums", {"doi": "10.1000/DRUMS"})):  # its id and its DOI
        data = _work(key, "Avalanches in Rotating Drums")
        data["metadata"] |= holds
        store.write_record(project / "works" / f"{key}.yaml", schema.Work.model_validate(data))
    api, agents = FakeApi(ANSWERS), Agents(project.parent / "fake")
    (result,) = _run(project, launcher=agents, transport=api).pdfs  # a found PDF by the evidence its staged record holds, title aside
    assert (result.outcome, result.reason) == ("conflict", "work W18 is held by the works 2023_Avalanches, 2023_Drums")
    assert (api.calls, agents.calls) == ([], [])


@pytest.mark.parametrize("year", [2021, None], ids=["dated", "undated"])
def test_a_work_identified_from_its_pdf_alone_is_created_with_a_quoted_year_and_waits_without_one(project: Path, year: int | None) -> None:
    page = "A Thesis on Sand Ripples\nOttilie Brunhilde Quast\nUniversity of Nowhere, 2021\nAbstract: ripples."  # no DOI, no source row
    (project.parent / "elsewhere" / "thesis.pdf").write_bytes(_pdf([page]))
    value: dict[str, Any] = {"branch": "pdf", "title": "A Thesis on Sand Ripples", "names": [{"family": "Quast", "given": "Ottilie Brunhilde"}]}
    quotes = {"title_quote": value["title"], "byline_quote": "Ottilie Brunhilde Quast", **({"year_quote": "Nowhere, 2021"} if year else {})}
    value |= {"year": year} | {name: {"page": 1, "place": "Title page", "quote": quote} for name, quote in quotes.items()}
    agents, api = Agents(project.parent / "fake", identity={"value": value}), FakeApi(ANSWERS)
    (result,) = _run(project, "elsewhere/thesis.pdf", launcher=agents, transport=api).pdfs
    assert [stage for _, stage in agents.calls] == ["worker", "checker", "worker", "checker"]  # the proposal, then the check of the work
    if year is None:  # no year is invented: the identified work keeps waiting
        assert (result.outcome, "identified from its PDF alone without an evidenced year" in result.reason) == ("pending", True)
        return
    assert (result.outcome, result.key) == ("created", "2021_Quast_Thesis_on_Sand")
    work = store.load_project(project).works["2021_Quast_Thesis_on_Sand"]
    source, identity = work.metadata.identified_from, work.metadata.identity
    assert (source.artifact if source else None, work.metadata.doi, work.metadata.openalex_id, api.calls) == ("pdf", None, None, [])
    assert identity is not None
    assert identity.year is not None  # its evidence and identification cite the filed PDF, as every other PDF source reference does
    assert _pdf_refs(work.model_dump(mode="json")) == {result.pdf_name}


def _pdf_refs(value: object) -> set[str]:
    """Return the ref of every PDF source reference in a record's JSON outside its audit, which is history."""
    if isinstance(value, list):
        return set().union(*map(_pdf_refs, value))
    if not isinstance(value, dict):
        return set()
    own = {value["ref"]} if value.get("artifact") == "pdf" else set()
    return own.union(*(_pdf_refs(item) for name, item in value.items() if name != "audit"))


RIPPLES, DUNES = "1999_Ripples_Draft", "1999_Dunes_Draft"
LIFECYCLE = {  # work: its text layer, broken in the title block, and the page OCR reads, a year printed only on the ripples' one
    RIPPLES: ("A Thes1s on Sand R1pples by 0tt1l1e", "A Thesis on Sand Ripples\nOttilie Brunhilde Quast\nUniversity of Nowhere, 2021\nAbstract."),
    DUNES: ("Dune5 W1thout Date5", "Dunes Without Dates\nAdalbert Theodor Dune\nUniversity of Elsewhere\nAbstract: dunes."),
}


def _pdf_only(title: str, byline: tuple[str, str], year: str | None) -> dict[str, Any]:
    """Return a PDF-only identity proposal quoting its title, its byline (given names, family) and its year, if any, on page 1."""
    quotes = {"title_quote": title, "byline_quote": " ".join(byline)} | ({"year_quote": year} if year else {})
    value = {"branch": "pdf", "title": title, "names": [{"family": byline[1], "given": byline[0]}], "year": int(year[-4:]) if year else None}
    return value | {name: {"page": 1, "place": "Title page", "quote": quote} for name, quote in quotes.items()}


def test_a_pdf_only_identity_replayed_on_forced_ocr_is_checked_and_relocated_by_the_rekey(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cache, runs, recognised = project.parent / "cache", project.parent / "review", {}
    for key, (layer, page) in LIFECYCLE.items():
        data = _pdf([layer])
        (project / "pdfs" / f"{key}.pdf").write_bytes(data)
        store.write_record(project / "works" / f"{key}.yaml", schema.Work.model_validate(_work(key, "Draft", pdf=hashlib.sha256(data).hexdigest())))
        recognised[hashlib.sha256(data).hexdigest()] = (page,)
    monkeypatch.setattr(ocr, "recognize_pages", lambda data, _threads: recognised[hashlib.sha256(data).hexdigest()])
    forced = [text.recover_page_texts(project / "pdfs" / f"{key}.pdf", cache / "pages", threads=1, force=True) for key in LIFECYCLE]
    assert forced == ["recovered", "recovered"]  # the usable but broken text layers replaced by OCR
    values = {RIPPLES: _pdf_only("A Thesis on Sand Ripples", ("Ottilie Brunhilde", "Quast"), "Nowhere, 2021")}
    values[DUNES] = _pdf_only("Dunes Without Dates", ("Adalbert Theodor", "Dune"), None)
    agents = Agents(project.parent / "fake", identity={"values": values})
    review_run.run(project, runs / "r1", cache / "pages", works=list(LIFECYCLE), items="metadata", launcher=agents)
    accepted = review_run.accepted(runs / "r1" / review_run.PROPOSALS, project, cache / "pages")
    api = FakeApi({})
    report = importer.identify.identify_works(project, cache, keys=list(LIFECYCLE), proposals=accepted, env={}, transport=api)
    assert ([entry.replayed for entry in accepted.values()], [result.route for result in report.works], api.calls) == ([True] * 2, ["pdf"] * 2, [])
    review_run.run(project, runs / "r2", cache / "pages", works=list(LIFECYCLE), items="metadata", launcher=Agents(project.parent / "fake"))
    review_apply.apply(project, runs / "r2", cache / "pages")
    works = store.load_project(project).works
    assert [_current(project, works[key]) for key in LIFECYCLE] == [True, True]  # the four checks on the OCR page texts
    rekeyed = rekey.rekey_project(project, project.parent / "rekeyed", cache / "pages")
    assert rekeyed.retained[DUNES] == (rekey.UNRESOLVED, "identified from its PDF alone without an evidenced year")
    work = store.load_project(project.parent / "rekeyed").works[rekeyed.keys[RIPPLES]]
    assert work.metadata.pdf is not None
    assert work.metadata.identity is not None
    assert (work.key, _pdf_refs(work.model_dump(mode="json"))) == ("2021_Quast_Thesis_on_Sand", {work.metadata.pdf.name})  # its evidence relocated


@pytest.mark.parametrize("stage", ["ready", "publishing"])
def test_a_candidate_whose_page_texts_changed_after_its_check_gets_a_fresh_run(project: Path, stage: str) -> None:
    if stage == "ready":  # the publication finds the checks stale: the PDF waits and nothing of it is written
        with pytest.MonkeyPatch.context() as patch:
            _during(patch, project, _repaged)
            (waiting,) = _run(project, "elsewhere/new.pdf").pdfs
        assert (waiting.outcome, "missing or stale checks" in waiting.reason) == ("pending", True)
    else:  # interrupted after its PDF was copied under its persisted name
        _interrupted(project, "reports/pdf_sources.tsv", "elsewhere/new.pdf")
        _repaged(project)
    assert _intake(project, "elsewhere/new.pdf")[0]["stage"] == ("pending" if stage == "ready" else stage)
    agents = Agents(project.parent / "fake")
    (result,) = _run(project, "elsewhere/new.pdf", launcher=agents).pdfs
    assert (result.outcome, result.key, result.pdf_name) == ("created", NEW_KEY, NEW_PDF)
    assert [(group.parent.name, role) for group, role in agents.calls] == [("r2", "worker"), ("r2", "checker")]
    assert _current(project, store.load_project(project).works[NEW_KEY])


@pytest.mark.parametrize(
    ("returned", "repaged"),
    [(False, False), (False, True), (True, False)],
    ids=["killed-in-a-record-replacement", "killed-then-new-page-texts", "interrupted-after-it-returned"],
)
def test_an_interrupted_apply_is_completed_by_the_next_import_and_only_new_page_texts_give_a_fresh_run(
    project: Path,
    returned: bool,  # noqa: FBT001 - a parameter
    repaged: bool,  # noqa: FBT001 - a parameter
) -> None:
    apply, publish = review_apply.apply, common.files.replace_text

    def killed(path: Path, text: str, *, temporary: Path | None = None) -> None:
        if temporary is not None and temporary.name.startswith(".review."):  # the apply's replacement of the staged record
            temporary.write_text(text[: len(text) // 2], encoding="utf-8")
            msg = "injected kill"
            raise SystemExit(msg)
        publish(path, text, temporary=temporary)

    def interrupted(stage: Path, run: Path, cache: Path) -> review_apply.ApplyReport:
        apply(stage, run, cache)  # complete, its report published and its marker removed; the intake state not yet written
        msg = "injected kill"
        raise SystemExit(msg)

    with pytest.MonkeyPatch.context() as patch:
        if returned:
            patch.setattr(review_apply, "apply", interrupted)
        else:
            patch.setattr(common.files, "replace_text", killed)
        with pytest.raises(SystemExit, match="injected kill"):
            _run(project, "elsewhere/new.pdf")
    assert (_candidate(project, "elsewhere/new.pdf") / "project" / f"{common.locks.PENDING}r1").exists() is not returned
    if repaged:  # while the killed apply waits for its recovery
        _repaged(project)
    agents = Agents(project.parent / "fake")
    (result,) = _run(project, "elsewhere/new.pdf", launcher=agents).pdfs
    assert (result.outcome, result.key, result.pdf_name) == ("created", NEW_KEY, NEW_PDF)
    assert [(group.parent.name, role) for group, role in agents.calls] == ([("r2", "worker"), ("r2", "checker")] if repaged else [])
    assert _current(project, store.load_project(project).works[NEW_KEY])


def test_a_checked_candidate_whose_staged_work_is_not_identified_stays_pending_and_files_nothing(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    apply = review_apply.apply

    def unidentifying(stage: Path, run: Path, cache: Path) -> review_apply.ApplyReport:
        report = apply(stage, run, cache)
        for key, work in store.load_project(stage).works.items():  # the checks stay current: their digest leaves these out
            if work.metadata.identified_from is not None:
                _set_metadata(stage, key, identified_from=None, openalex_id=None, doi=None)
        return report

    monkeypatch.setattr(review_apply, "apply", unidentifying)
    new, quiet = _run(project, "elsewhere/new.pdf", "elsewhere/quiet.pdf", launcher=Agents(project.parent / "fake", identity=REJECT)).pdfs
    assert (new.outcome, quiet.outcome) == ("pending", "pending")
    assert new.reason.startswith("not identified: ")
    assert quiet.reason.startswith("not identified: no DOI and no title; ")
    assert f"rejected: {REJECT['reason']}" in quiet.reason  # the identity unit the checker confirmed rejected
    assert set(store.load_project(project).works) == {ALPHA, BETA, GAMMA}


def test_a_checked_byline_without_transliteration_stays_pending_with_its_values(project: Path) -> None:
    _serve(project, "elsewhere/wang.pdf", WANG)
    agents = Agents(project.parent / "fake")
    (result,) = _run(project, "elsewhere/wang.pdf", launcher=agents).pdfs
    assert result.outcome == "pending"
    assert result.reason.startswith(f"{rekey.UNRESOLVED}: author name '王' keeps characters without ASCII transliteration")
    state, work = _intake(project, "elsewhere/wang.pdf")
    assert (state["stage"], state["reason"], work.metadata.citation_label, work.metadata.title) == (
        "pending",
        result.reason,
        "王 (2023)",
        "Lattice Gas Flow",
    )
    assert set(store.load_project(project).works) == {ALPHA, BETA, GAMMA}
    assert [result.reason for result in _run(project, "elsewhere/wang.pdf", launcher=agents).pdfs] == [result.reason]
    assert len(agents.calls) == 2  # the applied check is not run again


def test_a_bibliography_verified_on_page_images_names_the_work_also_without_usable_text(tmp_path: Path) -> None:
    blank = _pages_pdf(("",))  # a page without text layer
    data = _lee(LEE)
    data["metadata"] |= {"doi": "10.1/lee", "identified_from": {"artifact": "openalex", "ref": "W1"}}
    data["metadata"]["pdf"]["sha256"] = hashlib.sha256(blank).hexdigest()
    (tmp_path / "cache" / "pages").mkdir(parents=True)  # the identification's page-text cache under the cache folder
    (tmp_path / "lee.pdf").write_bytes(blank)
    work = schema.Work.model_validate(_on_images(data, blank))
    assert importer._eligible(work, tmp_path / "lee.pdf", tmp_path / "cache") == ""


def _taken_key(project: Path) -> None:
    """Add a work whose key is the new work's key in other case."""
    store.write_record(project / "works" / f"{NEW_KEY.lower()}.yaml", schema.Work.model_validate(_work(NEW_KEY.lower(), "Another Work")))


def _holder(project: Path) -> None:
    """Add a work that holds the new work's DOI and declares no PDF."""
    store.write_record(project / "works" / "2023_Lin_Neural.yaml", schema.Work.model_validate(_work("2023_Lin_Neural", "Neural", doi="10.1000/new")))


def _restaged(project: Path) -> None:
    """Replace the staged PDF's bytes."""
    staged = _candidate(project, "elsewhere/new.pdf") / "project" / "pdfs" / f"nd_intake_{_sha(project, 'elsewhere/new.pdf')}.pdf"
    staged.write_bytes(_pdf(["Neural Operators for Fluid Flow, another version."]))


def _repaged(project: Path) -> None:
    """Replace the staged PDF's page texts in the cache by others."""
    _serve(project, "elsewhere/new.pdf", ["Neural Operators for Fluid Flow\nAnnabelle Lin, Bonifacio Su and Cyprian Wu\ndoi 10.1000/new. Corrected."])


def _rewritten(project: Path) -> None:
    """Replace the bytes of the given PDF; its snapshot stays."""
    (project.parent / "elsewhere" / "new.pdf").write_bytes(_pdf(["Neural Operators for Fluid Flow, rewritten."]))


def _unrecorded(project: Path) -> None:
    """Remove the staged work's record file."""
    (_candidate(project, "elsewhere/new.pdf") / "project" / "works" / f"nd_intake_{_sha(project, 'elsewhere/new.pdf')}.yaml").unlink()


@pytest.mark.parametrize(
    ("change", "expected"),
    [  # the first outcome, its work or part of its reason, and the outcome one import later
        (_restaged, ("pending", "not the one the record of work 2023_Lin_Su_etal_Neural_Operators names", "pending")),
        (_repaged, ("pending", "missing or stale checks of metadata.authors", "created")),
        (_rewritten, ("pending", "elsewhere/new.pdf changed while it was read", "created")),
        (_unrecorded, ("pending", "holds no work nd_intake_", "pending")),
        (_taken_key, ("created", "2023a_Lin_Su_etal_Neural_Operators", "")),
        (_holder, ("attached", "2023_Lin_Neural", "")),
    ],
    ids=["staged-bytes", "page-binding", "given-bytes", "staged-record", "case-insensitive-key", "identity-holder"],
)
def test_the_publication_decides_again_under_the_lock(project: Path, change: Callable[[Path], None], expected: tuple[str, str, str]) -> None:
    with pytest.MonkeyPatch.context() as patch:
        _during(patch, project, change)
        result, other = _run(project, "elsewhere/new.pdf", "elsewhere/alias.pdf").pdfs
    outcome, detail, later = expected
    assert other.outcome == "created"  # another PDF of the import goes on
    if outcome != "pending":
        assert (result.outcome, result.key) == (outcome, detail)
        assert _intake(project, "elsewhere/new.pdf")[0]["stage"] == "filed"  # complete, so no later import names it
        assert _run(project).pdfs == ()
        return
    assert (result.outcome, result.key, detail in result.reason) == ("pending", None, True)  # it waits, and nothing of it is written
    assert (NEW_KEY in store.load_project(project).works, (project / "pdfs" / NEW_PDF).exists()) == (False, False)
    (retried,) = _run(project).pdfs  # from its stage: after a fresh run, from its snapshot, or pending again without a raise
    assert retried.outcome == later


def test_a_holder_of_the_alias_doi_that_identified_the_pdf_gets_it_under_the_lock(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    alias = schema.Work.model_validate(_work("2024_Alias", "Granular Jets", doi="10.1000/alias"))  # not the canonical DOI the record holds
    _during(monkeypatch, project, lambda folder: store.write_record(folder / "works" / "2024_Alias.yaml", alias))
    (result,) = _run(project, "elsewhere/alias.pdf").pdfs
    assert (result.outcome, result.key, result.reason) == ("attached", "2024_Alias", "")
    assert set(store.load_project(project).works) == {ALPHA, BETA, GAMMA, "2024_Alias"}


def test_a_pdf_filed_when_the_import_began_that_no_work_declares_now_is_pending(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _during(monkeypatch, project, lambda folder: _set_metadata(folder, ALPHA, pdf=None))
    (result,) = _run(project, "inbox/a_filed.pdf").pdfs
    assert (result.outcome, result.key, result.pdf_name, result.reason) == ("pending", None, None, importer._CHANGED)


def test_an_interrupted_publication_whose_name_another_work_took_meanwhile_waits_and_another_pdf_is_created(project: Path) -> None:
    _interrupted(project, f"works/{NEW_KEY}.yaml", "elsewhere/new.pdf")  # its PDF copied and its source row written
    _taken_key(project)
    before = _state(project, report=False)
    waiting, created = _run(project, "elsewhere/new.pdf", "elsewhere/alias.pdf").pdfs
    reason = f"its interrupted publication as {NEW_KEY}, {NEW_PDF} meets a name held by now"
    assert (waiting.outcome, waiting.key, waiting.reason, created.outcome) == ("pending", None, reason, "created")
    after = _state(project, report=False)
    changed = {name for name in after if before.get(name) != after[name]}
    assert changed == {f"works/{created.key}.yaml", f"pdfs/{created.pdf_name}", "reports/pdf_sources.tsv"}
    assert set(before) <= set(after)  # the copied PDF is kept and never overwritten
    state = _intake(project, "elsewhere/new.pdf")[0]
    assert (state["stage"], state["reason"], state["key"], state["pdf_name"]) == ("pending", reason, NEW_KEY, NEW_PDF)


def test_an_interrupted_publication_keeps_the_original_path_of_the_import_that_staged_it(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(project.parent)
    _interrupted(project, f"works/{NEW_KEY}.yaml", Path("elsewhere/new.pdf"))  # after the source list, given relative
    (result,) = _run(project, "elsewhere/new.pdf").pdfs  # given by its absolute path now
    assert (result.outcome, result.key, result.source) == ("created", NEW_KEY, "elsewhere/new.pdf")
    assert (project / "reports" / "pdf_sources.tsv").read_text(encoding="utf-8").endswith(f"\telsewhere/new.pdf\t{result.sha256}\n")


def _printed(project: Path) -> Agents:
    """Return the fake agents that read the twin of the new work's PDF as its published version."""
    return Agents(project.parent / "fake", published={f"nd_intake_{_sha(project, 'elsewhere/printed.pdf')}": PRINTED})


def test_staged_twins_of_a_new_work_create_the_published_one_and_a_later_import_meets_the_other_with_its_holder(project: Path) -> None:
    _run(project, "elsewhere/new.pdf", launcher=failing)  # staged, its check stopped
    other, printed = _run(project, "elsewhere/new.pdf", "elsewhere/printed.pdf", launcher=_printed(project)).pdfs  # the other version first
    winner = (project.parent / "elsewhere" / "printed.pdf").as_posix()
    assert (printed.outcome, printed.key, printed.pdf_name) == ("created", NEW_KEY, NEW_PDF)
    assert (other.outcome, other.key, other.reason) == ("conflict", None, f"identifies the same work W8 as {winner}, which goes first")
    bibliography = store.load_project(project).works[NEW_KEY].metadata.bibliography
    assert bibliography is not None
    assert bibliography.version == "published"
    printed, other = _run(project, "elsewhere/printed.pdf").pdfs  # the other one retained
    assert (printed.outcome, printed.key) == ("filed", NEW_KEY)
    assert (other.outcome, other.key, other.reason) == ("conflict", NEW_KEY, f"work {NEW_KEY} holds the PDF {NEW_PDF}")


def test_an_interrupted_publication_goes_first_among_the_staged_twins_of_its_work(project: Path) -> None:
    _interrupted(project, "reports/pdf_sources.tsv", "elsewhere/new.pdf")  # its names persisted and its PDF copied
    printed, resumed = _run(project, "elsewhere/printed.pdf", launcher=_printed(project)).pdfs  # the published version, given first
    winner = (project.parent / "elsewhere" / "new.pdf").as_posix()
    assert (resumed.outcome, resumed.key, resumed.pdf_name) == ("created", NEW_KEY, NEW_PDF)
    assert (printed.outcome, printed.key, printed.reason) == ("conflict", None, f"identifies the same work W8 as {winner}, which goes first")
    assert _intake(project, "elsewhere/new.pdf")[0]["stage"] == "filed"


def test_an_interrupted_publication_that_meets_a_holder_waits_while_another_pdf_of_the_import_is_created(project: Path) -> None:
    _interrupted(project, "reports/pdf_sources.tsv", "elsewhere/new.pdf")  # its names persisted and its PDF copied
    _holder(project)
    holder = store.load_project(project).works["2023_Lin_Neural"]
    created, waiting = _run(project, "elsewhere/alias.pdf").pdfs
    assert (created.outcome, waiting.outcome, waiting.key, waiting.pdf_name) == ("created", "pending", None, None)
    reason = f"its interrupted publication as {NEW_KEY}, {NEW_PDF} meets work 2023_Lin_Neural now; its PDF may lie in pdfs/ under that name"
    assert waiting.reason == reason
    works = store.load_project(project).works
    assert (works["2023_Lin_Neural"], set(works)) == (holder, {ALPHA, BETA, GAMMA, "2023_Lin_Neural", created.key})  # it gains no PDF
    assert (project / "pdfs" / NEW_PDF).read_bytes() == (project.parent / "elsewhere" / "new.pdf").read_bytes()  # kept, never overwritten
    state = _intake(project, "elsewhere/new.pdf")[0]
    assert (state["stage"], state["reason"], state["key"], state["pdf_name"]) == ("pending", reason, NEW_KEY, NEW_PDF)


def test_an_interrupted_publication_that_meets_a_holder_leaves_its_twin_to_attach(project: Path) -> None:
    _interrupted(project, "reports/pdf_sources.tsv", "elsewhere/new.pdf")  # its names persisted and its PDF copied
    _holder(project)
    printed, waiting = _run(project, "elsewhere/printed.pdf").pdfs  # its twin, found outside the intake
    reason = f"its interrupted publication as {NEW_KEY}, {NEW_PDF} meets work 2023_Lin_Neural now; its PDF may lie in pdfs/ under that name"
    assert (printed.outcome, printed.key, waiting.outcome, waiting.reason) == ("attached", "2023_Lin_Neural", "pending", reason)
    pdf = store.load_project(project).works["2023_Lin_Neural"].metadata.pdf
    assert pdf == schema.PdfFile(name="2023_Lin_Neural.pdf", sha256=_sha(project, "elsewhere/printed.pdf"))


def test_the_names_of_a_waiting_publication_stay_reserved(project: Path) -> None:
    _interrupted(project, f"works/{NEW_KEY}.yaml", "elsewhere/new.pdf")  # its PDF copied and its source row written
    _holder(project)  # which its publication meets now: it waits
    sequel, waiting = _run(project, "elsewhere/sequel.pdf").pdfs  # another work whose checked data give the same key
    assert (sequel.outcome, sequel.key, waiting.outcome) == ("created", "2023a_Lin_Su_etal_Neural_Operators", "pending")
    rows = (project / "reports" / "pdf_sources.tsv").read_text(encoding="utf-8").splitlines()
    assert [row.split("\t")[0] for row in rows[2:]] == [NEW_KEY, sequel.key]  # no row clash


def test_staged_twins_of_a_held_work_attach_the_first_and_the_other_meets_its_holder(project: Path) -> None:
    for path in ("elsewhere/new.pdf", "elsewhere/printed.pdf"):  # each staged, its check stopped
        _run(project, path, launcher=failing)
    _holder(project)
    results = {result.source.rpartition("/")[2]: result for result in _run(project, launcher=_printed(project)).pdfs}
    winner = (project.parent / "elsewhere" / "printed.pdf").as_posix()
    assert (results["printed.pdf"].outcome, results["printed.pdf"].key) == ("attached", "2023_Lin_Neural")
    assert (results["new.pdf"].outcome, results["new.pdf"].reason) == ("conflict", f"identifies the same work W8 as {winner}, which goes first")
    (other,) = _run(project).pdfs
    assert (other.outcome, other.key, other.reason) == ("conflict", "2023_Lin_Neural", "work 2023_Lin_Neural holds the PDF 2023_Lin_Neural.pdf")


def test_twins_of_other_identities_create_one_work_and_the_other_meets_it(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _run(project, "elsewhere/new.pdf", launcher=failing)  # staged, its check stopped
    apply, key = review_apply.apply, f"nd_intake_{_sha(project, 'elsewhere/new.pdf')}"

    def crossref(stage: Path, run: Path, cache: Path) -> review_apply.ApplyReport:  # its work as Crossref identifies it: its DOI is its identity
        report = apply(stage, run, cache)
        if key in store.load_project(stage).works:
            _set_metadata(stage, key, openalex_id=None, identified_from=schema.SourceRef(artifact="crossref", ref="10.1000/new"))
        return report

    monkeypatch.setattr(review_apply, "apply", crossref)
    new, printed = _run(project, "elsewhere/new.pdf", "elsewhere/printed.pdf", launcher=_printed(project)).pdfs
    winner = (project.parent / "elsewhere" / "printed.pdf").as_posix()
    assert (printed.outcome, printed.key) == ("created", NEW_KEY)
    assert (new.outcome, new.reason) == ("conflict", f"identifies the same work 10.1000/new as {winner}, which goes first")
    (again,) = _run(project).pdfs
    assert (again.outcome, again.key) == ("conflict", NEW_KEY)
    assert set(store.load_project(project).works) == {ALPHA, BETA, GAMMA, NEW_KEY}  # one work for the DOI


@pytest.mark.parametrize("holder", [None, "2023_Lin_Neural"], ids=["new-work", "pdf-less-holder"])
def test_twins_given_together_are_both_staged_and_the_published_one_goes_on(project: Path, holder: str | None) -> None:
    if holder is not None:  # the work `_holder` adds
        _holder(project)
    given = ("elsewhere/new.pdf", "elsewhere/printed.pdf")
    other, printed = _run(project, *given, launcher=_printed(project)).pdfs  # nothing staged before
    key, name = (NEW_KEY, NEW_PDF) if holder is None else (holder, f"{holder}.pdf")
    winner = (project.parent / "elsewhere" / "printed.pdf").as_posix()
    assert (printed.outcome, printed.key, printed.pdf_name) == ("created" if holder is None else "attached", key, name)
    assert (other.outcome, other.key, other.reason) == ("conflict", None, f"identifies the same work W8 as {winner}, which goes first")
    assert [_intake(project, path)[0]["stage"] for path in given] == ["ready", "filed"]  # both staged
    for path in given:  # the snapshots suffice
        (project.parent / path).unlink()
    (other,) = _run(project).pdfs
    assert (other.outcome, other.key, other.reason) == ("conflict", key, f"work {key} holds the PDF {name}")


def _kill(_: Path) -> None:
    msg = "injected kill"
    raise SystemExit(msg)


def test_a_ready_staged_candidate_goes_before_a_found_pdf_of_its_work_which_meets_the_holder_when_given_again(project: Path) -> None:
    with pytest.MonkeyPatch.context() as patch:  # staged and checked, killed before its publication: it stays ready
        _during(patch, project, _kill)
        with pytest.raises(SystemExit, match="injected kill"):
            _run(project, "elsewhere/new.pdf")
    assert _intake(project, "elsewhere/new.pdf")[0]["stage"] == "ready"
    _holder(project)
    holder, winner = "2023_Lin_Neural", (project.parent / "elsewhere" / "new.pdf").as_posix()
    agents = Agents(project.parent / "fake")
    printed, staged = _run(project, "elsewhere/printed.pdf", launcher=agents).pdfs  # found outside the intake, then the retained candidate
    assert (staged.outcome, staged.key, staged.pdf_name, agents.calls) == ("attached", holder, f"{holder}.pdf", [])  # decided by its publication
    assert (printed.outcome, printed.key, printed.reason) == ("conflict", None, f"identifies the same work W8 as {winner}, which goes first")
    assert not _candidate(project, "elsewhere/printed.pdf").exists()
    (printed,) = _run(project, "elsewhere/printed.pdf").pdfs
    assert (printed.outcome, printed.key, printed.reason) == ("conflict", holder, f"work {holder} holds the PDF {holder}.pdf")


def test_twins_of_a_work_whose_record_declares_a_pdf_are_conflicts_with_its_reason_and_never_staged(project: Path) -> None:
    (project.parent / "elsewhere" / "g_twin.pdf").write_bytes(_pdf([*INBOX["g_held.pdf"], "Supplement."]))
    given, reason = ("inbox/g_held.pdf", "elsewhere/g_twin.pdf"), f"work {GAMMA} holds the PDF {GAMMA}.pdf"
    assert [(result.outcome, result.key, result.reason) for result in _run(project, *given).pdfs] == [("conflict", GAMMA, reason)] * 2
    assert not any(_candidate(project, path).exists() for path in given)


def _reprinted(project: Path) -> None:
    """Replace the bytes of the given twin of the new work's PDF; its snapshot stays."""
    (project.parent / "elsewhere" / "printed.pdf").write_bytes(_pdf(["Neural Operators for Fluid Flow, reprinted."]))


def test_a_waiting_winner_leaves_its_twin_to_be_created_in_the_same_import(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _run(project, "elsewhere/new.pdf", launcher=failing)  # staged, its check stopped
    agents = _printed(project)
    _during(monkeypatch, project, _reprinted)  # the published twin, which goes first, waits
    new, printed = _run(project, "elsewhere/new.pdf", "elsewhere/printed.pdf", launcher=agents).pdfs
    assert (printed.outcome, printed.reason.endswith("elsewhere/printed.pdf changed while it was read")) == ("pending", True)
    assert (new.outcome, new.key, new.pdf_name) == ("created", NEW_KEY, NEW_PDF)  # the plan made again, not only without the winner
    pdf = store.load_project(project).works[NEW_KEY].metadata.pdf
    assert pdf == schema.PdfFile(name=NEW_PDF, sha256=_sha(project, "elsewhere/new.pdf"))


def test_two_failing_pdfs_both_wait_and_the_third_is_created(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (project / "pdfs" / f"{BETA}.pdf").write_bytes(b"a stray file of the attached work's PDF name")
    _during(monkeypatch, project, _rewritten)
    attach, new, alias = _run(project, "inbox/f_attach.pdf", "elsewhere/new.pdf", "elsewhere/alias.pdf").pdfs  # one pass per waiting PDF
    assert (attach.outcome, new.outcome, alias.outcome) == ("pending", "pending", "created")
    assert attach.reason.endswith("exists with other bytes and is never overwritten")
    assert new.reason.endswith("elsewhere/new.pdf changed while it was read")
    assert set(store.load_project(project).works) == {ALPHA, BETA, GAMMA, alias.key}


def test_a_pdf_that_fails_again_while_it_waits_refuses_the_import_before_any_write(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def again(*_: object) -> str:
        raise importer._PdfError(0, "injected failure")

    monkeypatch.setattr(importer, "_sources_text", again)  # a check the waiting PDF fails too: the guard of the bound refuses
    before = _state(project)
    with pytest.raises(RuntimeError, match=r"f_attach\.pdf fails again while it waits: injected failure"):
        _run(project, "inbox/f_attach.pdf")
    assert _state(project) == before


STAGE_DAMAGE = {  # damage to a retained candidate staged with a stopped check: the start of its reason
    "leftover-record-file": "its intake stopped: Invalid project folder",
    "missing-record": "its intake stopped: the staged project",
    "unparsable-run-plan": "its intake stopped: while parsing",
    "unreadable-state": "its intake state does not load: ",
    "foreign-state": "its intake state does not load: ",
}


@pytest.mark.parametrize("damage", list(STAGE_DAMAGE))
def test_a_retained_candidate_whose_stage_does_not_load_stays_pending(project: Path, damage: str) -> None:
    _run(project, "elsewhere/new.pdf", launcher=failing)  # staged, its check stopped
    folder = _candidate(project, "elsewhere/new.pdf")
    if damage == "leftover-record-file":  # a record file the staged project refuses
        (folder / "project" / "works" / "leftover.yaml").write_text("key: leftover\n", encoding="utf-8")
    elif damage == "missing-record":  # a staged project that loads without its work
        (folder / "project" / "works" / f"nd_intake_{folder.name}.yaml").unlink()
    elif damage == "unparsable-run-plan":  # of its stopped run, which the import resumes
        (folder / "runs" / "r1" / "run.yaml").write_text("plan: [unclosed\n", encoding="utf-8")
    elif damage == "unreadable-state":
        (folder / "state.json").write_text('{"source": ', encoding="utf-8")
    else:  # the state of a PDF that no folder of the intake holds
        state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
        (folder / "state.json").write_text(json.dumps(state | {"sha256": "f" * 64}), encoding="utf-8")
    given = ("elsewhere/alias.pdf", "elsewhere/new.pdf") if "stopped" in STAGE_DAMAGE[damage] else ("elsewhere/alias.pdf",)  # given: advanced
    created, waiting = _run(project, *given).pdfs
    assert (created.outcome, waiting.outcome, waiting.sha256) == ("created", "pending", folder.name)
    assert waiting.reason.startswith(STAGE_DAMAGE[damage])
    if "stopped" in STAGE_DAMAGE[damage]:  # its state loads and holds the reason
        assert json.loads((folder / "state.json").read_text(encoding="utf-8"))["reason"] == waiting.reason
    else:  # under its intake folder, its state as it is
        assert waiting.source == folder.as_posix()
    assert set(store.load_project(project).works) == {ALPHA, BETA, GAMMA, created.key}


@pytest.mark.parametrize("linked", ["works", "project"], ids=["staged-write-folder", "staged-project"])
def test_a_retained_candidate_whose_stage_or_staged_write_folder_is_a_symbolic_link_waits_and_nothing_behind_the_link_changes(
    project: Path, linked: str
) -> None:
    _run(project, "elsewhere/new.pdf", launcher=failing)  # staged, its check stopped
    stage, other = _candidate(project, "elsewhere/new.pdf") / "project", project.parent / "other"  # another project, never locked here
    if linked == "project":  # the whole staged project lies there: every write of the advance would land in it
        stage.rename(other)
        stage.symlink_to(other, target_is_directory=True)
    else:
        (other / "reports").mkdir(parents=True)
        (other / common.locks.PROJECT_FILE).write_text("name: other\n", encoding="utf-8")
        (other / "reports" / "notes.md").write_text("the owner's notes\n", encoding="utf-8")
        shutil.rmtree(stage / "works")
        (stage / "works").symlink_to(other / "reports", target_is_directory=True)
    before = {path: path.read_bytes() for path in other.rglob("*") if path.is_file()}
    (result,) = _run(project).pdfs  # advances the retained candidate
    assert (result.outcome, f"{linked}/: a symbolic link" in result.reason) == ("pending", True)
    assert {path: path.read_bytes() for path in other.rglob("*") if path.is_file()} == before


@pytest.mark.parametrize("first", [True, False], ids=["first-import", "retry"])
def test_every_publication_syncs_the_project_folder_once_pdfs_and_reports_exist_before_its_first_write(
    project: Path, monkeypatch: pytest.MonkeyPatch, *, first: bool
) -> None:
    if first:  # the first import creates `pdfs/`; a retry finds it from a run that may have died before its entry was synced
        (project / "pdfs").rmdir()
    events, sync, publish = [], common.files.sync_folder, common.files.write_new_bytes

    def noted(folder: Path) -> None:
        events.append((folder, (project / "pdfs").is_dir() and (project / "reports").is_dir()))
        sync(folder)

    def published(path: Path, data: bytes, **options: Path | None) -> None:
        events.append((path, None))
        publish(path, data, **options)

    monkeypatch.setattr(common.files, "sync_folder", noted)
    monkeypatch.setattr(common.files, "write_new_bytes", published)
    (result,) = _run(project, "inbox/f_attach.pdf").pdfs
    first_write = next(index for index, (path, ready) in enumerate(events) if ready is None and path.is_relative_to(project))
    assert (result.outcome, (project.resolve(), True) in events[:first_write]) == ("attached", True)


@pytest.mark.parametrize("again", ["no-path", "file", "folder"])
def test_a_stopped_candidate_waits_for_an_import_without_path_or_one_that_gives_it(project: Path, pdfs: dict[str, bytes], again: str) -> None:
    _run(project, "elsewhere/new.pdf", launcher=failing)  # staged, its check stopped
    folder = _candidate(project, "elsewhere/new.pdf")
    stored, state = _intake(project, "elsewhere/new.pdf")[0]["reason"], (folder / "state.json").read_bytes()
    agents = Agents(project.parent / "fake")
    created, waiting = _run(project, "elsewhere/alias.pdf", launcher=agents).pdfs  # gives another PDF only
    assert (created.outcome, waiting.outcome, waiting.reason) == ("created", "pending", f"{stored}; {importer._UNGIVEN}")
    assert ((folder / "state.json").read_bytes(), any(folder in cwd.parents for cwd, _ in agents.calls)) == (state, False)
    if again == "folder":  # the same bytes inside a given folder
        (project.parent / "again").mkdir()
        (project.parent / "again" / "copy.pdf").write_bytes(pdfs["elsewhere/new.pdf"])
    (result,) = _run(project, *{"no-path": (), "file": ("elsewhere/new.pdf",), "folder": ("again",)}[again], launcher=agents).pdfs
    assert (result.outcome, result.key, any(folder in cwd.parents for cwd, _ in agents.calls)) == ("created", NEW_KEY, True)


@pytest.mark.parametrize("again", ["without-path", "under-another-path"])
def test_a_found_pdf_whose_attachment_waits_is_retained_and_attached_from_its_snapshot_without_an_agent_call(
    project: Path, pdfs: dict[str, bytes], again: str
) -> None:
    stray, original = project / "pdfs" / f"{BETA}.pdf", project.parent / "inbox" / "f_attach.pdf"
    stray.write_bytes(b"a stray file of the attached work's PDF name")
    folder = _candidate(project, "inbox/f_attach.pdf")
    (waiting,) = _run(project, "inbox/f_attach.pdf").pdfs
    assert (waiting.outcome, waiting.reason.endswith("exists with other bytes and is never overwritten")) == ("pending", True)
    state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
    assert (state["stage"], state["reason"], state["dois"]) == ("pending", waiting.reason, ["10.1000/beta"])
    stray.unlink()
    original.unlink()  # given once from a folder that is gone by now: the snapshot suffices
    given = () if again == "without-path" else ("elsewhere/again.pdf",)  # the same bytes given again: its original path stays its source
    for path in given:
        (project.parent / path).write_bytes(pdfs["inbox/f_attach.pdf"])
    agents = Agents(project.parent / "fake")
    (result,) = _run(project, *given, launcher=agents).pdfs
    assert (result.outcome, result.key, result.pdf_name, result.source, agents.calls) == ("attached", BETA, f"{BETA}.pdf", original.as_posix(), [])
    assert store.load_project(project).works[BETA].metadata.pdf == schema.PdfFile(name=f"{BETA}.pdf", sha256=folder.name)
    assert stray.read_bytes() == pdfs["inbox/f_attach.pdf"]
    rows = (project / "reports" / "pdf_sources.tsv").read_text(encoding="utf-8")
    assert rows.endswith(f"{BETA}\t{BETA}.pdf\t{original.as_posix()}\t{folder.name}\n")
    assert json.loads((folder / "state.json").read_text(encoding="utf-8"))["stage"] == "filed"


def test_an_interrupted_attachment_given_again_under_another_path_is_filed_under_its_original_path(project: Path, pdfs: dict[str, bytes]) -> None:
    stray, original = project / "pdfs" / f"{BETA}.pdf", project.parent / "inbox" / "f_attach.pdf"
    stray.write_bytes(b"a stray file of the attached work's PDF name")
    _run(project, "inbox/f_attach.pdf")  # its attachment waits: retained
    stray.unlink()
    _interrupted(project, "reports/import.md")  # attached from its snapshot: its record written, its intake not marked filed
    assert store.load_project(project).works[BETA].metadata.pdf == schema.PdfFile(name=f"{BETA}.pdf", sha256=_sha(project, "inbox/f_attach.pdf"))
    assert _intake(project, "inbox/f_attach.pdf")[0]["stage"] == "pending"
    (project.parent / "elsewhere" / "again.pdf").write_bytes(pdfs["inbox/f_attach.pdf"])
    (result,) = _run(project, "elsewhere/again.pdf").pdfs  # the same bytes under another path
    stage = _intake(project, "inbox/f_attach.pdf")[0]["stage"]
    assert (result.outcome, result.key, result.source, stage) == ("filed", BETA, original.as_posix(), "filed")  # its intake complete


def test_a_retained_found_pdf_whose_page_texts_no_longer_match_its_identification_is_not_attached(project: Path) -> None:
    stray = project / "pdfs" / f"{BETA}.pdf"
    stray.write_bytes(b"a stray file of the attached work's PDF name")
    _run(project, "inbox/f_attach.pdf")  # its attachment waits: retained, identified by its own DOI
    _serve(project, "inbox/f_attach.pdf", ["A Corrected Title Page by N. Other."])  # its page texts name another work now
    stray.unlink()
    (result,) = _run(project, launcher=failing).pdfs  # through its intake instead
    assert (result.outcome, store.load_project(project).works[BETA].metadata.pdf) == ("pending", None)
    assert _intake(project, "inbox/f_attach.pdf")[0]["stage"] == "pending"


@pytest.mark.parametrize("failure", ["staging", "after-the-rename"])
def test_a_found_pdf_whose_stage_fails_says_whether_it_is_retained(project: Path, monkeypatch: pytest.MonkeyPatch, failure: str) -> None:
    stray = project / "pdfs" / f"{BETA}.pdf"
    stray.write_bytes(b"a stray file of the attached work's PDF name")  # its attachment waits
    folder, write, sync = _candidate(project, "inbox/f_attach.pdf"), common.files.write_new_bytes, common.files.sync_folder

    def snapshot(path: Path, data: bytes) -> None:  # the snapshot, written before the stage's rename
        if path.name == f"nd_intake_{folder.name}.pdf":
            msg = "injected failure"
            raise OSError(msg)
        write(path, data)

    def synced(path: Path) -> None:  # the intake folder, synced right after the stage's rename (not the import's first sync of it)
        if path == folder.parent and folder.exists():
            msg = "injected failure"
            raise OSError(msg)
        sync(path)

    if failure == "staging":
        monkeypatch.setattr(common.files, "write_new_bytes", snapshot)
    else:
        monkeypatch.setattr(common.files, "sync_folder", synced)
    (waiting,) = _run(project, "inbox/f_attach.pdf").pdfs
    reason, retained = f"{stray} exists with other bytes and is never overwritten", failure != "staging"
    kept = "retained in the intake, but a write there failed" if retained else "not retained in the intake"
    assert (waiting.outcome, waiting.reason, folder.exists()) == ("pending", f"{reason}; {kept}: injected failure", retained)
    if retained:  # its reason published with its stage
        assert _intake(project, "inbox/f_attach.pdf")[0]["reason"] == reason


def test_a_stage_is_synced_whole_before_its_rename_publishes_it(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder, sync, synced = _candidate(project, "elsewhere/new.pdf"), common.files.sync_tree, []

    def noted(tree: Path) -> None:  # the private folder of the stage, then: its staged project complete, its name not published
        synced.append((tree.parent, tree.name.startswith(f".{folder.name}.partial-"), (tree / "project" / "resources").is_dir(), folder.exists()))
        sync(tree)

    monkeypatch.setattr(common.files, "sync_tree", noted)
    _run(project, "elsewhere/new.pdf", launcher=failing)  # staged, its check stopped: retained in the intake
    assert (synced, folder.is_dir()) == ([(folder.parent, True, True, False)], True)


def test_a_found_pdf_whose_holder_is_gone_by_the_publication_is_retained_and_a_later_import_creates_its_work(project: Path) -> None:
    holder = project / "works" / "2024_Alias.yaml"
    store.write_record(holder, schema.Work.model_validate(_work("2024_Alias", "Granular Jets", doi="10.1000/alias")))  # it would attach
    with pytest.MonkeyPatch.context() as patch:
        _during(patch, project, lambda _: holder.unlink())
        (waiting,) = _run(project, "elsewhere/alias.pdf").pdfs
    assert (waiting.outcome, waiting.reason) == ("pending", importer._CHANGED)
    assert _intake(project, "elsewhere/alias.pdf")[0]["reason"] == importer._CHANGED
    (project.parent / "elsewhere" / "alias.pdf").unlink()
    (result,) = _run(project).pdfs  # through the intake
    assert result.outcome == "created"
    assert set(store.load_project(project).works) == {ALPHA, BETA, GAMMA, result.key}


def test_an_interrupted_publication_that_meets_a_pdf_less_holder_is_never_attached(project: Path) -> None:
    _interrupted(project, "reports/pdf_sources.tsv", "elsewhere/new.pdf")  # its names persisted and its PDF copied
    _holder(project)
    holder = store.load_project(project).works["2023_Lin_Neural"]
    first = _run(project).pdfs  # it waits, pending with its names kept
    (again,) = _run(project).pdfs  # retained pending with persisted names: never decided as a found PDF (29.1)
    assert (first[0].outcome, again.outcome, again.reason) == ("pending", "pending", first[0].reason)
    assert store.load_project(project).works["2023_Lin_Neural"] == holder
    assert _intake(project, "elsewhere/new.pdf")[0]["key"] == NEW_KEY


def test_a_retained_identified_candidate_whose_holder_declares_a_pdf_is_a_conflict_without_an_agent_call(project: Path) -> None:
    _run(project, "elsewhere/new.pdf", launcher=failing)  # staged and identified, its check stopped
    holder = _work("2023_Lin_Neural", "Neural", doi="10.1000/new", pdf="c" * 64)
    store.write_record(project / "works" / "2023_Lin_Neural.yaml", schema.Work.model_validate(holder))
    folder, agents = _candidate(project, "elsewhere/new.pdf"), Agents(project.parent / "fake")
    state = (folder / "state.json").read_bytes()
    (result,) = _run(project, launcher=agents).pdfs
    assert (result.outcome, result.key, result.reason) == ("conflict", "2023_Lin_Neural", "work 2023_Lin_Neural holds the PDF 2023_Lin_Neural.pdf")
    assert ((folder / "state.json").read_bytes(), agents.calls) == (state, [])  # not advanced, still retained


def test_a_work_found_by_doi_that_stores_another_openalex_id_is_a_conflict(project: Path) -> None:
    _set_metadata(project, BETA, doi="10.1000/beta", openalex_id="W9")  # the DOI of the found work W2, another id
    (result,) = _run(project, "inbox/f_attach.pdf").pdfs
    assert (result.outcome, result.key) == ("conflict", BETA)
    assert re.fullmatch(r"identity conflict: .*W9.*W2", result.reason)


@pytest.mark.parametrize("holder", ["record", "file"])
def test_an_attachment_whose_pdf_name_another_work_declares_or_a_file_holds_in_other_case_is_a_conflict(project: Path, holder: str) -> None:
    if holder == "record":
        pdf = {"name": "2021_Beta_method.pdf", "sha256": "c" * 64}  # its key and a part: Beta's bare PDF name, case-folded
        other = _work("2021_Beta", "Beta") | {"metadata": {"title": "Beta", "citation_label": "Beta (2021)", "pdf": pdf}}
        store.write_record(project / "works" / "2021_Beta.yaml", schema.Work.model_validate(other))
        reason = "work 2021_Beta declares the PDF name 2021_Beta_method.pdf"
    else:  # a file no work declares
        (project / "pdfs" / f"{BETA.lower()}.pdf").write_bytes(b"an unclaimed file")
        reason = f"pdfs/{BETA.lower()}.pdf holds the PDF name {BETA}.pdf in other case"
    (result,) = _run(project, "inbox/f_attach.pdf").pdfs
    assert (result.outcome, result.key, result.reason) == ("conflict", BETA, reason)


def test_a_new_key_avoids_a_legacy_id_another_work_retains(project: Path) -> None:
    alpha = store.load_project(project).works[ALPHA]
    store.write_record(project / "works" / f"{ALPHA}.yaml", alpha.model_copy(update={"legacy_id": NEW_KEY}))
    (result,) = _run(project, "elsewhere/new.pdf").pdfs
    assert (result.outcome, result.key) == ("created", "2023a_Lin_Su_etal_Neural_Operators")
    assert keys.parse_citation_label(store.load_project(project).works[result.key].metadata.citation_label).names == ("Lin", "Su")


def test_a_new_pdf_name_avoids_a_file_that_holds_it_in_other_case(project: Path) -> None:
    (project / "pdfs" / NEW_PDF.upper()).write_bytes(b"an unclaimed file")
    (result,) = _run(project, "elsewhere/new.pdf").pdfs
    assert (result.outcome, result.key, result.pdf_name) == ("created", NEW_KEY, f"{NEW_KEY}_for_Fluid.pdf")


def test_the_report_keeps_repeated_spaces_of_an_original_path(project: Path, pdfs: dict[str, bytes]) -> None:
    (project.parent / "elsewhere" / "two  spaces.pdf").write_bytes(pdfs["inbox/c_no_doi.pdf"])
    report = _run(project, "elsewhere/two  spaces.pdf", launcher=failing)
    folder = (project.parent / "elsewhere").as_posix()
    assert f"| `'{folder}/two\\x20\\x20spaces.pdf'` | pending |" in report.path.read_text(encoding="utf-8")


def test_the_script_reports_a_pdf_that_pdfium_cannot_read_with_its_path(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    broken = project.parent / "elsewhere" / "broken.pdf"
    broken.write_bytes(b"%PDF-1.4\nnot a document\n")
    argv = ["import", "--project", str(project), "--cache", str(project.parent / "cache"), str(broken)]
    assert cli.main(argv) == 0  # status 0: the PDF waits and the import goes on, before any request
    assert capsys.readouterr().out.splitlines()[0] == "pending: 1"
    assert f"| `'{broken}'` | pending |  |  | PDF {broken} cannot be read: " in (project / "reports" / "import.md").read_text(encoding="utf-8")
    assert not _candidate(project, "elsewhere/broken.pdf").exists()  # never staged


def test_a_given_path_that_does_not_exist_refuses_the_import_before_anything_is_written(project: Path) -> None:
    before = _state(project)
    with pytest.raises(FileNotFoundError, match=r"elsewhere/missing\.pdf does not exist"):
        _run(project, "elsewhere/new.pdf", "elsewhere/missing.pdf")
    assert (_state(project), (project.parent / "cache" / "intake").exists()) == (before, False)


def test_a_held_project_lock_refuses_the_import_before_anything_is_written(project: Path) -> None:
    before = _state(project)
    with held(project / ".review.lock"), pytest.raises(RuntimeError, match=r"\.review\.lock is held"):
        _run(project, *BOTH)
    assert _state(project) == before


def test_a_pending_review_apply_refuses_the_import_before_anything_is_written(project: Path) -> None:
    (project / f"{common.locks.PENDING}r1").write_text("{}\n", encoding="utf-8")
    before = _state(project)
    with pytest.raises(common.locks.LockError, match=r"\.review\.pending\.r1.*recover"):
        _run(project, *BOTH)
    assert _state(project) == before


@pytest.mark.parametrize("link", ["retained", "given", "dangling"])
def test_a_candidate_intake_folder_that_is_a_symbolic_link_refuses_the_import_before_it_is_read(project: Path, link: str) -> None:
    other, sha256 = project.parent / "other", _sha(project, "elsewhere/new.pdf")  # another project, whose lock the import does not hold
    (other / sha256).mkdir(parents=True)
    (other / common.locks.PROJECT_FILE).write_text("name: other\n", encoding="utf-8")
    (other / sha256 / "state.json").write_text(json.dumps({"source": "elsewhere/new.pdf", "sha256": sha256, "stage": "pending"}), encoding="utf-8")
    intake = importer._namespace(project, project.parent / "cache")
    intake.mkdir(parents=True)
    (intake / sha256).symlink_to(other / ("gone" if link == "dangling" else sha256), target_is_directory=True)  # a matching state there
    before, theirs = _state(project), _state(other)
    with pytest.raises(common.locks.LockError, match="symbolic link"):
        _run(project, *(() if link == "retained" else ("elsewhere/new.pdf",)))
    assert (_state(project), _state(other)) == (before, theirs)


def test_the_script_without_a_path_reports_a_held_project_lock_in_one_line(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(http.KEY_VARIABLE, "test-key")  # no key warning on stderr
    argv = ["import", "--project", str(project), "--cache", str(project.parent / "cache")]  # a retry
    with held(project / ".review.lock"), pytest.raises(SystemExit) as caught:  # a RuntimeError would reach the interpreter as a traceback
        cli.main(argv)
    lines = capsys.readouterr().err.splitlines()
    assert caught.value.code == 1
    assert len(lines) == 1
    assert lines[0].startswith("import failed: ")
    assert ".review.lock is held" in lines[0]
