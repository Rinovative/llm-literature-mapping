"""Run the offline steps of the recall test: export a reference project's works, score a search project against them.

Responsibilities:
  - `export`: write the reference of a project as a new YAML file and print its path, the works per tier and the
    file's sha256
  - `score`: read a reference file, score the candidates and works of a search project against it, write `recall.yaml`
    and `recall.md` as new files into the output folder (created when missing) and print the verdict line

Design principles:
  - Thin orchestration: the reference, the matching, the counts and the report text live in `literature_evidence_map.sources.recall`
  - A refused input, an output inside any project folder (resolved, `common.locks.require_outside`) or an existing output entry, a dangling
    link included, and a held project lock exit with status 1 and the error on stderr before
    anything is written; a failed recall is a result (status 0, the verdict printed)
  - Every output file is written into its folder's real path (`common.locks.resolve_new`), the folder checked before the
    file, so a link at the file never routes the check out of the project its staging would lie in; the `score` folder
    is created where missing and synced up to its mount (`common.files.ensure_folders`)
  - `score` reads the search project under its lock (`literature_evidence_map.sources.recall`, on a local file system), so it runs on the
    login node; it writes nothing into the project it reads but the project's permanent lock file, which the search
    created already

This module does NOT:
  - Run the search, query an API or set up the isolated search project (the procedure is in the Notes)

Notes:
  The recall test is an internal tool of the author, not needed to use the tool (`docs/development.md`). It measures how
  much of a known reference set a search finds. Procedure: the search runs in an isolated search project, a copy of the
  reference project's `records/project.yaml` and `records/taxonomy/` with empty `records/works/`, `records/resources/` and
  `records/candidates/` and `records/exclusions.yaml` holding `[]`, so no reference work enters the search; the copy drops the `evidence` lists of
  `records/taxonomy/building_blocks.yaml`, which name implementations of the reference works. `export` writes the
  reference. The query and snowball runs then run on the login node in the search project; `score` reads it under its
  lock and writes `recall.yaml` and `recall.md` into the output folder, nothing into either project. A reference work
  counts as found when a candidate or a work of the search project holds its OpenAlex id or its DOI (a title match is a
  diagnostic only); the counts are per tier and pooled over the core tiers, with every miss and its cause, and the
  benchmark is reached when the core tiers pooled reach at least 90 % (rounded up).
  Usage (from the checkout):
    python scripts/recall_test.py export --project A --out FILE
    python scripts/recall_test.py score --project S --reference FILE --out DIR

"""

import argparse
import hashlib
import os
import sys
from collections import Counter
from pathlib import Path

import yaml

from literature_evidence_map import common, project, sources


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Export the reference of the recall test or score a search project against it.")
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export", help="write the reference works of a project to a new file")
    export.add_argument("--project", type=Path, required=True, help="reference project folder")
    export.add_argument("--out", type=Path, required=True, help="new reference YAML file")
    score = commands.add_parser("score", help="score the candidates and works of a search project against a reference")
    score.add_argument("--project", type=Path, required=True, help="search project folder")
    score.add_argument("--reference", type=Path, required=True, help="reference YAML file written by export")
    score.add_argument("--out", type=Path, required=True, help="output folder, created when missing")
    return parser.parse_args()


def _new(path: Path) -> Path:
    """Return a new output file's path in its folder's real path (`common.locks.resolve_new`), its folder outside every project."""
    common.locks.require_outside(path.parent)  # first: an entry there, a dangling link included, never routes the check past it
    return common.locks.resolve_new(path)[0]


def _export(folder: Path, out: Path) -> None:
    target = _new(out)
    reference = sources.recall.export_reference(folder)
    common.files.write_new_text(target, project.store.dump_record(reference))
    print(f"reference: {target}")
    for tier, count in Counter(work.tier for work in reference.works).items():
        print(f"{tier}: {count}")
    print(f"sha256: {hashlib.sha256(target.read_bytes()).hexdigest()}")


def _score(folder: Path, reference_file: Path, out: Path) -> None:
    common.locks.require_outside(out)
    reference = sources.recall.Reference.model_validate(project.store.read_yaml(reference_file))
    recall = sources.recall.score(folder, reference)
    outputs = {out / "recall.yaml": project.store.dump_record(recall), out / "recall.md": sources.recall.render_markdown(recall)}
    if existing := [str(path) for path in outputs if os.path.lexists(path)]:  # a dangling link too, which the publication would refuse
        msg = f"output files exist: {', '.join(existing)}"
        raise FileExistsError(msg)
    common.files.ensure_folders(out)
    for path, text in outputs.items():
        common.files.write_new_text(_new(path), text)  # refuses a file created since the check
    print(sources.recall.verdict(recall))


def main() -> None:
    """Run the subcommand, or exit with status 1 on a refused input or an existing output file."""
    args = _arguments()
    try:
        if args.command == "export":
            _export(args.project, args.out)
        else:
            _score(args.project, args.reference, args.out)
    except (ValueError, OSError, yaml.YAMLError, common.locks.LockError) as error:
        print(f"recall test failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error


if __name__ == "__main__":
    main()
