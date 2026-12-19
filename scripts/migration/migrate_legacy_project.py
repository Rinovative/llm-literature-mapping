"""Migrate a legacy literature project into a new project folder.

Responsibilities:
  - Load the migration config, run the migration and write the validated project folder with its reports
  - Print the record counts and the path of the contradiction report

Design principles:
  - Thin orchestration: validation, mapping, merging and writing live in `llm_literature_mapping.migration`
  - A failed migration or validation exits with status 1 and the error on stderr; the output folder is never overwritten

This module does NOT:
  - Write to an existing path, choose the final storage place or decide between conflicting readings

Notes:
  Usage (from the checkout):
    python scripts/migration/migrate_legacy_project.py --config C --out O

"""

import argparse
import sys
from pathlib import Path

from llm_literature_mapping import common, migration


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Migrate a legacy literature project into a new project folder.")
    parser.add_argument("--config", type=Path, required=True, help="migration config (YAML)")
    parser.add_argument("--out", type=Path, required=True, help="new project folder")
    return parser.parse_args()


def main() -> None:
    """Run the migration and report the counts, or exit with status 1 on a refused input."""
    args = _arguments()
    try:
        config = migration.run.load_config(args.config)
        project = migration.run.migrate(config)
        migration.run.write_project(project, args.out, pdf_root=config.pdf_root)
    except (ValueError, OSError, common.locks.LockError) as error:  # an output inside a project too
        print(f"migration failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    for name, count in migration.report.summarize(project).items():
        print(f"{name}: {count}")
    print(f"report: {args.out / 'reports' / 'migration.md'}")


if __name__ == "__main__":
    main()
