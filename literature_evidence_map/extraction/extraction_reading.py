"""The reading folder of a project: page texts, work list and reading order as files, so a reading agent needs no command.

Responsibilities:
  - Choose the works to read: the named ones, else every shown work with a PDF and without a claim
  - Replace `records/reading/` with one `<key>.txt` per work (title, citation, what is filed so far, the addresses of code,
    weights and data in the text, then the page file of `extraction_inputs`), `works.md`, the list to divide among agents,
    `brief.md`, the reading order (`render_brief`), and `targets.md`, every work of the project as the target of a relation,
    apart from the reading order because it is long and rarely needed
  - Name each chosen work whose PDF is missing, unreadable or without usable text, instead of writing it

Design principles:
  - An agent reads and writes files here and runs nothing; its update files `<key>.yaml` enter the project through `store`
  - Every allowed value in the reading order, its example included, comes from the project as loaded for this call
  - What is filed stays: the page file names the filed values, links, claims, matrix columns, implementations and relations,
    which the reading order has an agent leave out of its file, so a second reading of a named work only adds
  - The first reading of a work is not lost: its update file refuses the replacement as long as the work has no claim; the
    update file of a work read again goes with the folder, since nothing shows whether it was stored
  - The works follow the project's one sorting, so neighbours in the list are related

This module does NOT:
  - Start an agent, check or store its update files, or recover the text of a PDF (`recover-texts`)

Notes:
  The update file is the one `store` takes in the data format version 3: an assignment names its guiding question by id,
  a field not given stays, and `add_implementations` and `add_relations` leave the stored items as they are.

"""

import re
import shutil
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from literature_evidence_map import common, evidence
from literature_evidence_map.outputs import outputs_checks as checks
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_sorting as sorting
from literature_evidence_map.project import project_store as store
from literature_evidence_map.sources import sources_identify as identify

from . import extraction_inputs as inputs

WORK_LIST, BRIEF, TARGETS = "works.md", "brief.md", "targets.md"
_PAGES = "pages"  # the page-text folder of the cache folder, as `sources_identify` keeps it
_HELD = "another writer of the project runs"
_LANGUAGES: Mapping[schema.Language, str] = {"de": "German", "en": "English"}
_FILED = ("tier", "cluster", "area", "method", "contribution", "also_clusters", "method_tags")  # what the lists offer
_QUOTE = "verbatim passage of the body, 20 letters or more"
# an address on a site that holds code, weights or data, read on over a line end after `/`, `-` or `_`
_LINK = re.compile(
    r"(?:github\.com|gitlab\.com|bitbucket\.org|sourceforge\.net|huggingface\.co|zenodo\.org|figshare\.com|osf\.io|codeocean\.com|kaggle\.com)"
    r"/(?:\r?\n)?(?:[\w.~%?=&#/-]|(?<=[/_-])\r?\n(?=\w))+",
    re.IGNORECASE,
)
_BRIEF = """# Reading order: {title}

You get the keys of some works. For each one read `<key>.txt` in this folder, judge the work and write one update file `<key>.yaml` beside it. Use
only the tools Read and Write and run no command. The main session files your files with `store`, which finds each quote in the PDF text; whether a
quote carries its statement is your judgment. Write all texts in {language}. Read a long text in parts: abstract, method, results, conclusion.

## Per work
- `classification`: every field not filed yet, with values of the lists below only. The tier is the work's role for this project, not its quality;
  `core` follows the tier and is given with it. Leave out a field whose list is not below, and `method` when no listed one fits.
- What is filed stays: your file leaves out everything that the lines `Filed:` at the top of `<key>.txt` name (values, texts, claim slots, matrix
  columns, implementations, relations). Add only what the paper gives beyond it: a missing slot or cell, another approach, a further relation. Where
  you would decide otherwise, say so in your answer.
- `display`: `description`, one sentence on what the work does and why it matters for this project, and 2 to 5 `keywords`.
- `claims`: `result` where the project uses it, any other slot only when the paper states it.
- `add_implementations`: one, or two for two separate approaches, each with 1 to 3 `assignments` of a building block to the guiding question it
  serves.
- `matrix`: only cells the paper supports, each with its quote and a code of the column's own matrix; join several codes of a cell with `+`.
- `add_relations`: only to works of `targets.md` in this folder, which lists the key and title of every work of the project; read it when a paper
  builds on, compares itself with or cites work that could be one of them.
- `links`: the code (`code`), weights (`weights`) or data (`access`) the authors publish for this work, not the software of others they use. The line
  `Links:` at the top of `<key>.txt` names the addresses of such sites in the text; look at the passage before you take one.
- Leave out a section the example below does not show. Never write a status or an id of your own.

## Quotes
- Copy a quote verbatim from one page, at least 20 letters, without a formula, a line number of your reading tool or a `=== page N ===` line.
- Take it from the body: results, method, conclusion or a caption. Abstract and introduction serve only as a further passage (`supporting`, two at
  most).
- `page` is the N of the page's `=== page N ===` line, `place` the section, table, figure or equation («Sec. 4.2», «Table 1»).
- Claim no more than the quote carries: a simulated result stays «in simulation».

## Numbers
- Every number of a statement stands in one of its quotes. Otherwise add a `supporting` passage that holds it, or drop the number.

## Relations
- `extends`: develops the other work further. `uses`: takes over its method, code, testbed or data. `compares`: compares its own results with it.
  `cites`: everything else, also a standard equation of a classic.
- The quote shows what the role says; for `cites` the citing passage is enough. `detail` says it in a few words.
- Check the entry in the reference list first: a conference version, a second part or another year is another work.
- A relation filed as `cites` that the text shows to be `uses`, `extends` or `compares` goes into your answer with its quote and page, not into your
  file: only the main session changes a filed relation.

## Update file
The shape of `<key>.yaml`; the values are examples, the texts yours. Put a text that holds a colon or a quotation mark in quotes.

```yaml
{example}```

## Answer
One line per work: its key, «written» or why not (also when the paper gives nothing beyond what is filed), what you could not decide (no listed value
fits, the work does not fit the project) and which filed value you would decide otherwise. Below it one line per filed `cites` relation of the work
that is more: the target, the role, the quote and its page.
"""


@dataclass(frozen=True, slots=True)
class Reading:
    """What a call wrote: the reading folder, the page count of each work written, and each work left out with its reason."""

    path: Path
    works: Mapping[str, int]
    skipped: Mapping[str, str]


def _section(title: str, rows: Iterable[str]) -> list[str]:
    """Return the lines of a list of the reading order, none without rows."""
    lines = [f"- {row}" for row in rows]
    return ["", f"## {title}", *lines] if lines else []


def _current[E: schema.VocabularyEntry](entries: Sequence[E]) -> list[E]:
    """Return the entries of an area or method list a classification may newly choose."""
    return [entry for entry in entries if not entry.retired]


def _clusters(taxonomy: store.Taxonomy) -> dict[str, str]:
    """Return the label of every cluster a work may name: each sub-theme and each cluster without one, in the project's sorting."""
    parents = {cluster.parent for cluster in taxonomy.topic_clusters}
    return {section.key: section.text for section in sorting.sections(taxonomy) if section.key not in parents}


def _method(entry: schema.MethodEntry) -> str:
    """Return the row of a method with its family, where the project names one."""
    return f"`{entry.name}`{f' (family {entry.family})' if entry.family else ''}: {entry.description}"


def _lists(project: store.Project) -> list[str]:
    """Return the project's current lists, the ones without an entry left out."""
    settings, taxonomy = project.settings, project.taxonomy
    lines = _section("Inclusion criteria", settings.inclusion_criteria)
    lines += _section("Contribution types (`contribution`)", [", ".join(schema.CONTRIBUTION_LABELS["en"])])
    lines += _section("Tiers (`tier`)", (f"`{tier.key}` (core {str(tier.core).lower()}) {tier.label}: {tier.description}" for tier in settings.tiers))
    lines += _section("Clusters and sub-themes (`cluster`, `also_clusters`)", (f"`{key}`: {text}" for key, text in _clusters(taxonomy).items()))
    lines += _section("Areas (`area`)", (f"`{entry.name}`: {entry.description}" for entry in _current(taxonomy.areas)))
    lines += _section("Methods (`method`)", map(_method, _current(taxonomy.methods)))
    lines += _section(
        "Method families (`method_tags`, those beyond the family of the method)", (f"`{e.code}`: {e.label}" for e in taxonomy.method_families)
    )
    lines += _section("Keywords by group (`keywords`)", (f"{group.group}: {', '.join(group.terms)}" for group in taxonomy.keywords))
    lines += _section("Claim slots (`claims`)", [", ".join(settings.claims)] if settings.claims else [])
    lines += _section("Guiding questions (`question` of an assignment: the id)", (f"`{q.id}` {q.name}: {q.task}" for q in taxonomy.guiding_questions))
    groups = (
        f"{group.name} (questions {', '.join(group.guides)}; blocks {', '.join(group.members)}): {group.description}"
        for group in taxonomy.method_groups
    )
    lines += _section("Method groups (which blocks serve which question)", groups)
    lines += _section("Building blocks (`block`)", (f"`{block.id}` {block.name}: {block.description}" for block in taxonomy.building_blocks))
    lines += _section("Aspects (`aspects`, `transfer_aspects`)", (f"`{aspect.code}`: {aspect.label}" for aspect in taxonomy.aspects))
    for matrix in settings.matrices:
        lines += _section(f"Matrix columns ({matrix.label})", (f"`{column.key}`: {column.label}" for column in matrix.columns))
        lines += _section(f"Matrix codes ({matrix.label})", (f"`{code.code}`: {code.meaning}" for code in matrix.codes))
    return lines


def example(project: store.Project) -> dict[str, Any]:
    """Return an update file in the exact shape an agent writes, with values of the project's current lists and only the sections it can fill."""
    settings, taxonomy = project.settings, project.taxonomy
    quoted = {"quote": _QUOTE, "page": 4, "place": "Table 1"}
    tier = settings.tiers[0] if settings.tiers else None
    choices = {
        "tier": tier.key if tier else None,
        "cluster": next(iter(_clusters(taxonomy)), None),
        "area": next((entry.name for entry in _current(taxonomy.areas)), None),
        "method": next((entry.name for entry in _current(taxonomy.methods)), None),
    }
    keywords = [term for group in taxonomy.keywords for term in group.terms][:2]
    supporting = [{"quote": "a further verbatim passage, only where it adds something", "page": 1, "place": "Abstract"}]
    entry: dict[str, Any] = {
        "key": "<key>",  # no real key, which a copied example would overwrite
        "classification": {"contribution": "procedure", "core": bool(tier and tier.core)} | {name: value for name, value in choices.items() if value},
        "display": {"description": "One sentence."} | ({"keywords": keywords} if keywords else {}),
    }
    if settings.claims:
        first, *others = settings.claims
        entry["claims"] = {first: {"text": "One statement.", **quoted, "supporting": supporting}} | {
            name: {"text": "One statement.", **quoted} for name in others
        }
    if matrix := next((entry for entry in settings.matrices if entry.columns and entry.codes), None):  # the first with a cell to fill
        column = matrix.columns[0].key
        entry["matrix"] = {"cells": {column: matrix.codes[0].code}, "quotes": {column: quoted}}
    if taxonomy.building_blocks and taxonomy.guiding_questions:
        question = taxonomy.guiding_questions[0]
        entry["add_implementations"] = [
            {
                "name": "Short name of the approach",
                "question": question.name,
                "task": "What it does in the work.",
                "how": {"text": "How it does it.", **quoted},
                **({"aspects": [taxonomy.aspects[0].code]} if taxonomy.aspects else {}),
                "assignments": [{"block": taxonomy.building_blocks[0].id, "question": question.id}],
            }
        ]
    entry["links"] = {"code": [{"label": "Code of the authors", "url": "https://...", "kind": "code"}]}
    if project.works:
        entry["add_relations"] = [{"role": "extends", "target": next(iter(project.works)), "detail": "What it develops further.", **quoted}]
    return {"works": [entry]}


def render_brief(project: store.Project) -> str:
    """Return the reading order of the project as Markdown: the rules, the shape of the update file and the current lists."""
    shape = yaml.safe_dump(example(project), allow_unicode=True, sort_keys=False, width=10**6)
    brief = _BRIEF.format(title=project.settings.title, language=_LANGUAGES[project.settings.language], example=shape)
    return "\n".join([brief.rstrip("\n"), *_lists(project), ""])


def _chosen(project: store.Project, keys: Sequence[str]) -> list[schema.Work]:
    """Return the works to read in the project's sorting (module Responsibilities), refusing a key of no shown work."""
    if unknown := [key for key in keys if key not in project.works]:
        msg = f"no shown work of the project: {', '.join(unknown)}"
        raise ValueError(msg)
    works = [work for _, group in sorting.works_by_section(project) for work in group]
    return [work for work in works if (work.key in keys if keys else work.metadata.pdf is not None and work.claims == schema.Claims())]


def _filed(work: schema.Work, *, tiers: bool) -> str:
    """Return the lines of a work's page file that name what is filed so far, empty without anything.

    One line names the values of the classification (`_FILED`, `core`), the link lists, the display texts, the claim slots
    and the matrix columns with a code, one each implementation with its blocks, and one the relations.
    """
    values = [(name, getattr(work.classification, name)) for name in _FILED]
    named = [f"{name} {' and '.join(value) if isinstance(value, list) else value}" for name, value in values if value]
    if work.classification.tier or (work.classification.core and not tiers):  # `core` follows the tier and is open as long as that is
        named.append(f"core {str(work.classification.core).lower()}")
    named += [f"links.{name}" for name in ("code", "weights", "access") if getattr(work.links, name)]
    named += [f"display.{name}" for name in ("description", "keywords") if getattr(work.display, name)]
    named += [f"claims.{slot}" for slot, claim in work.claims if claim is not None]
    named += [f"matrix.{column}" for column, code in work.matrix.cells.items() if code is not None]
    lines = [", ".join(named)] if named else []
    for item in work.implementations:
        blocks = ", ".join(dict.fromkeys(assignment.block for assignment in item.assignments))
        lines.append(f"implementation {item.name} ({f'blocks {blocks}' if blocks else 'no block'})")
    if work.relations:
        lines.append(f"relations {', '.join(f'{relation.role} {relation.target}' for relation in work.relations)}")
    return "".join(f"Filed: {line}\n" for line in lines)


def _links(pages: Sequence[str]) -> str:
    """Return the line of a work's page file that names the addresses of code, weights and data in its text (`_LINK`), empty without one."""
    found = dict.fromkeys("".join(match[0].split()).rstrip(".-_/") for page in pages for match in _LINK.finditer(page))
    return f"Links: {', '.join(f'https://{link}' for link in found)}\n" if found else ""


def _free(target: Path, project: store.Project) -> None:
    """Refuse a reading folder that holds an update file of a work that still has no claim."""
    open_files = [f"{key}.yaml" for key, work in project.works.items() if work.claims == schema.Claims() and (target / f"{key}.yaml").exists()]
    if open_files:
        msg = f"{common.paths.READING} holds update files of works without a claim: {', '.join(open_files)}; store or delete them first"
        raise ValueError(msg)


def write_texts(folder: Path, cache: Path, keys: Sequence[str] = ()) -> Reading:
    """Replace the project's reading folder under the project lock (module Responsibilities).

    Parameters
    ----------
    folder : Path
        Project folder on a local file system.
    cache : Path
        Existing cache folder outside every project, whose `pages/` holds the page texts; a PDF without an entry there is
        extracted into it.
    keys : Sequence[str]
        The works to read; none takes every shown work with a PDF and without a claim.

    Returns
    -------
    Reading
        The works written with their page counts and the ones left out with their reasons.

    Raises
    ------
    ValueError
        If the project does not load, a key names no shown work, or the reading folder is not free to replace (`_free`);
        nothing is changed then.
    FileNotFoundError
        If the cache folder has no `pages/`.
    common.locks.LockError
        If the project lock is held, the project lies on no local file system or the cache inside a project.

    """
    common.locks.require_local(folder)
    pages_folder, target = cache / _PAGES, folder / common.paths.READING
    common.locks.require_outside(cache, pages_folder)
    if not pages_folder.is_dir():
        msg = f"the cache folder {cache} has no {_PAGES}/"
        raise FileNotFoundError(msg)
    with common.locks.hold_project(folder, _HELD):
        project = checks.shown_project(store.load_project(folder))
        works = _chosen(project, keys)
        _free(target, project)
        texts: dict[str, tuple[str, ...]] = {}
        skipped: dict[str, str] = {}
        for work in works:
            try:
                texts[work.key] = evidence.text.usable_pages(inputs.pdf_pages(folder, work, pages_folder)[1])
            except (ValueError, OSError, RuntimeError) as error:  # PDFium's error is a RuntimeError
                skipped[work.key] = str(error)
            else:
                if not texts[work.key]:
                    del texts[work.key]
                    skipped[work.key] = "its PDF has no usable text; recover it first (recover-texts)"
        written = [work for work in works if work.key in texts]
        files = {
            f"{work.key}.txt": "\n".join(
                [
                    work.metadata.title,
                    work.metadata.citation_label,
                    _filed(work, tiers=bool(project.settings.tiers)) + _links(texts[work.key]),
                    inputs.render_pages(texts[work.key]),
                ]
            )
            for work in written
        }
        rows = [(work.key, work.metadata.title, len(texts[work.key])) for work in written]
        files[WORK_LIST] = "\n".join([*identify.table("Works to read", ["Key", "Title", "Pages"], rows), ""]).lstrip("\n")
        files[BRIEF] = render_brief(project)
        targets = [f"- `{key}`: {work.metadata.title}" for key, work in project.works.items()]
        files[TARGETS] = "\n".join(["# Works a relation may name (`target`)", "", *targets, ""])
        if target.exists():
            shutil.rmtree(target)
        common.files.ensure_folders(target)
        for name, text in files.items():
            common.files.replace_text(target / name, text, temporary=folder / common.paths.SLOT)
    return Reading(target, {work.key: len(texts[work.key]) for work in written}, skipped)
