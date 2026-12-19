"""Run the offline steps of the D1 recall test: export a reference project's works, score a chain of search runs against them.

Responsibilities:
  - `export`: write the reference of a project as a new YAML file and print its path, the works per tier and the
    file's sha256
  - `score`: read a reference file, score the chain of a search project's runs that ends in `--run` against it, write
    `recall.yaml` and `recall.md` as new files into the output folder (created when missing) and print the verdict line

Design principles:
  - Thin orchestration: the reference, the matching, the counts and the report text live in `llm_literature_mapping.sources.recall`
  - A refused input, an output inside the `--project` folder (both resolved) or an existing output entry, a dangling
    link included, and a held project lock or pending review apply exit with status 1 and the error on stderr before
    anything is written; a failed recall is a result (status 0, the verdict printed)
  - `score` reads the search project under its lock (`llm_literature_mapping.sources.recall`, on a local file system), so it runs on the
    login node; it writes nothing into the project it reads but the project's permanent lock file, which the search
    created already

This module does NOT:
  - Run the search, query an API or set up the isolated search project (docs/PLAN.md section 4.10 names the procedure)

Notes:
  Usage (from the checkout):
    python scripts/recall_test.py export --project A --out FILE
    python scripts/recall_test.py score --project S --run LAST --reference FILE --out DIR
    (LAST is the chain's last run; the chain follows its predecessor links back to the query run)

"""

import argparse
import hashlib
import os
import sys
from collections import Counter
from pathlib import Path

import yaml

from llm_literature_mapping import common, project, sources


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Export the reference of the D1 recall test or score a search run against it.")
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export", help="write the reference works of a project to a new file")
    export.add_argument("--project", type=Path, required=True, help="reference project folder")
    export.add_argument("--out", type=Path, required=True, help="new reference YAML file")
    score = commands.add_parser("score", help="score a complete chain of search runs against a reference")
    score.add_argument("--project", type=Path, required=True, help="search project folder")
    score.add_argument("--run", required=True, help="id of the chain's last search run")
    score.add_argument("--reference", type=Path, required=True, help="reference YAML file written by export")
    score.add_argument("--out", type=Path, required=True, help="output folder, created when missing")
    return parser.parse_args()


def _check_outside(out: Path, folder: Path) -> None:
    """Refuse an output path inside the project folder, both resolved, so the script writes nothing into the project it reads."""
    if out.resolve().is_relative_to(folder.resolve()):
        msg = f"output {out} lies inside the project {folder}"
        raise ValueError(msg)


def _export(folder: Path, out: Path) -> None:
    _check_outside(out, folder)
    reference = sources.recall.export_reference(folder)
    common.files.write_new_text(out, project.store.dump_record(reference))
    print(f"reference: {out}")
    for tier, count in Counter(work.tier for work in reference.works).items():
        print(f"{tier}: {count}")
    print(f"sha256: {hashlib.sha256(out.read_bytes()).hexdigest()}")


def _score(folder: Path, run: str, reference_file: Path, out: Path) -> None:
    _check_outside(out, folder)
    reference = sources.recall.Reference.model_validate(project.store.read_yaml(reference_file))
    recall = sources.recall.score(folder, run, reference)
    outputs = {out / "recall.yaml": project.store.dump_record(recall), out / "recall.md": sources.recall.render_markdown(recall)}
    if existing := [str(path) for path in outputs if os.path.lexists(path)]:  # a dangling link too, which the publication would refuse
        msg = f"output files exist: {', '.join(existing)}"
        raise FileExistsError(msg)
    out.mkdir(parents=True, exist_ok=True)
    for path, text in outputs.items():
        common.files.write_new_text(path, text)  # refuses a file created since the check
    print(sources.recall.verdict(recall))


def main() -> None:
    """Run the subcommand, or exit with status 1 on a refused input or an existing output file."""
    args = _arguments()
    try:
        if args.command == "export":
            _export(args.project, args.out)
        else:
            _score(args.project, args.run, args.reference, args.out)
    except (ValueError, OSError, yaml.YAMLError, common.locks.LockError) as error:
        print(f"recall test failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error


if __name__ == "__main__":
    main()
