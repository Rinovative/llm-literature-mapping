"""Check a legacy literature-network page in headless Chromium and write screenshots and a report.

Responsibilities:
  - Run `llm_literature_mapping.outputs` page check with its defaults into a new folder and write `report.json` there
  - Print one summary line per run and exit 1 when the check is not ok

Design principles:
  - Thin orchestration: every check lives in `llm_literature_mapping.outputs`; `llm_literature_mapping.common.files` publishes the report atomically
  - Never overwrites: no entry may exist at the folder yet (a symbolic link included), and it is created in its parent's
    real path, which must lie outside every project folder (`common.locks.resolve_new`), and synced with every folder
    above it (`common.files.sync_path`); the page is only read

This module does NOT:
  - Change the page, choose widths, colour schemes or selection counts, or judge the layout

Notes:
  Usage (from the checkout; on ICE inside a Slurm job with `PLAYWRIGHT_BROWSERS_PATH=../runtime/playwright`):
    python scripts/migration/check_legacy_graph.py --page P --out-dir D

"""

import argparse
import json
import sys
from pathlib import Path

from llm_literature_mapping import common, outputs


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Check a legacy literature-network page in Chromium.")
    parser.add_argument("--page", type=Path, required=True, help="legacy literature-network page (read only)")
    parser.add_argument("--out-dir", type=Path, required=True, help="new folder for the screenshots and report.json")
    return parser.parse_args()


def main() -> None:
    """Check the page and write the report."""
    args = _arguments()
    out_dir, owner = common.locks.resolve_new(args.out_dir)  # an existing entry, a symbolic link included, raises FileExistsError
    if owner is not None:
        msg = f"output folder {args.out_dir} must lie outside every project folder"
        raise SystemExit(msg)
    out_dir.mkdir(parents=True)
    common.files.sync_path(out_dir)  # its entry and each new folder above it
    report = outputs.legacy_browser.check_page(args.page, out_dir)
    common.files.write_new_text(out_dir / "report.json", json.dumps(report, ensure_ascii=False, indent=1) + "\n")
    for run in report["runs"]:
        stages = run["stages"]
        good = sum(1 for stage in stages if stage["preset_matches"] and not stage["overflow_x"])
        print(
            f"width {run['width']} {run['scheme']}: {len(run['errors'])} errors,{len(run['failed_selections'])} failed selections, "
            f"{good}/{len(stages)} stages ok",
        )
    print(f"ok: {report['ok']}; report in {args.out_dir / 'report.json'}")
    sys.exit(0 if report["ok"] else 1)


if __name__ == "__main__":
    main()
