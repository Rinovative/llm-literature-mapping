"""The `bib-refresh` command's update of the publication data of every work of a project from Crossref and OpenAlex.

Responsibilities:
  - Look up every work of a project by its stored DOI or, without one, its OpenAlex id (`sources_publication.lookup`)
    and replace its `metadata.publication` where the lookup gives other data, each record written atomically
  - Return one outcome line per work key in key order (module Notes)

Design principles:
  - One writer per project: the refresh holds the project lock (`common.locks.hold_project`) on a project on a local
    file system and writes through the project's slot (`common.paths.SLOT`), like `store` and `import`
  - A record changes only in its publication data and only where the lookup found data that differs; a work without
    DOI or OpenAlex id, a miss and a failed lookup keep their record as it is, so a retry with the same cache folder
    changes nothing it already wrote

This module does NOT:
  - Search by title, change any other field, or judge the data against the PDF

Notes:
  Outcome lines (`<key>: <outcome>`):
    `added` (the work had none), `replaced`, `unchanged`, `no DOI or OpenAlex id`, `not found`, and
    `lookup failed: <reason>`.

"""

import os
from collections.abc import Mapping
from pathlib import Path

from literature_evidence_map import common
from literature_evidence_map.sources import sources_http as http
from literature_evidence_map.sources import sources_identify as identify
from literature_evidence_map.sources import sources_publication as publication

from . import project_store as store

_HELD = "another writer of the project runs"


def refresh(folder: Path, cache: Path, *, env: Mapping[str, str] = os.environ, transport: http.Transport = http.fetch) -> tuple[str, ...]:
    """Refresh the publication data of every work of the project under its lock and return one outcome line per work.

    Parameters
    ----------
    folder : Path
        The project folder, on a local file system.
    cache : Path
        Existing cache folder outside every project (`sources_identify.cache_client`).
    env : Mapping[str, str]
        The environment; it may hold `OPENALEX_API_KEY`.
    transport : http.Transport
        The request function of the lookups.

    Raises
    ------
    ValueError
        If the project does not load or a cache file is refused.
    common.locks.LockError
        If the project lies on no local file system, another writer holds its lock, or the cache folder lies inside a
        project.

    """
    common.locks.require_local(folder)
    client = identify.cache_client(cache, env, transport)
    lines: list[str] = []
    with common.locks.hold_project(folder, _HELD):
        for key, work in store.load_project(folder).works.items():
            metadata = work.metadata
            if not (metadata.doi or metadata.openalex_id):
                lines.append(f"{key}: no DOI or OpenAlex id")
                continue
            try:
                found = publication.lookup(client, metadata.doi, metadata.openalex_id)
            except http.SourceError as error:
                lines.append(f"{key}: lookup failed: {error}")
                continue
            if found is None or found == metadata.publication:
                lines.append(f"{key}: {'not found' if found is None else 'unchanged'}")
                continue
            record = work.model_copy(update={"metadata": metadata.model_copy(update={"publication": found})})
            store.write_record(folder / common.paths.WORKS / f"{key}.yaml", record, temporary=folder / common.paths.SLOT)
            lines.append(f"{key}: {'added' if metadata.publication is None else 'replaced'}")
    return tuple(lines)
