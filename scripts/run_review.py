"""Run, apply or recover a review run of a literature project.

Responsibilities:
  - Parse the subcommands `run`, `apply` and `recover` and call `review.run.run`, `review.apply.apply` or
    `review.apply.recover`
  - Print the path of the run's report or of the published apply report, and the stopped groups of a run on stderr

Design principles:
  - Thin orchestration: planning, agent calls, resume, apply and recovery live in `src.review`

This module does NOT:
  - Decide anything about groups, stages, attempts or outcomes

Notes:
  Usage (from the checkout):
    python scripts/run_review.py run --project P --run R --cache C [--works K ...] [--group-size N] [--parallel N]
    [--attempts N] [--timeout-min N] [--worker M:E] [--checker M:E] [--arbiter M:E] [--items statements|metadata]
    [--reclassify] (statements only)
    python scripts/run_review.py run --project P --run R --cache C --items screening [--rescreen-all | --rescreen ID ...]
    [--search-run Q] [--group-size N] [--parallel N] [--attempts N] [--timeout-min N] [--worker M:E] [--checker M:E]
    [--arbiter M:E] (no --works; --search-run not with --rescreen; the cache is required but not read)
    python scripts/run_review.py apply --project P --run R --cache C  (the pass comes from the run's plan)
    python scripts/run_review.py recover --project P --run R

"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from src import review


def _model(text: str) -> review.model.ModelConfig:
    name, _, effort = text.rpartition(":")
    if not name or not effort:
        msg = f"{text!r} is no MODEL:EFFORT"
        raise argparse.ArgumentTypeError(msg)
    return review.model.ModelConfig(model=name, effort=effort)


def _arguments(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run, apply or recover a review run of a literature project.")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="run or resume every group of the run")
    apply = commands.add_parser("apply", help="apply the run's accepted outcomes to the project")
    recover = commands.add_parser("recover", help="complete an apply a crash interrupted")
    for command in (run, apply, recover):
        command.add_argument("--project", type=Path, required=True, help="project folder")
        command.add_argument("--run", type=Path, required=True, help="run folder outside the project")
    for command in (run, apply):
        command.add_argument("--cache", type=Path, required=True, help="page-text cache folder outside the project")
    run.add_argument("--works", nargs="+", help="work keys in group order (default: every work of the project in key order)")
    run.add_argument(
        "--group-size",
        type=int,
        help=f"works per group (default and maximum {review.run.MAX_GROUP_SIZE}; screening: default {review.run.SCREENING_GROUP_SIZE},"
        f" maximum {review.run.MAX_SCREENING_GROUP_SIZE})",
    )
    run.add_argument("--parallel", type=int, default=2, help="agent calls at once (default 2)")
    run.add_argument("--attempts", type=int, default=2, help="attempts per stage before a group stops (default 2)")
    run.add_argument("--timeout-min", type=float, default=60, help="time limit per agent call in minutes (default 60)")
    run.add_argument(
        "--items", choices=["statements", "metadata", "screening"], default="statements", help="what the run reviews (default statements)"
    )
    rescreen = run.add_mutually_exclusive_group()
    rescreen.add_argument("--rescreen-all", action="store_true", help="screening: also candidates decided under the current criteria")
    rescreen.add_argument("--rescreen", nargs="+", metavar="ID", help="screening: exactly these candidates, in this order")
    run.add_argument("--search-run", metavar="Q", help="screening: only the hits of complete search run Q, the most supported first")
    run.add_argument("--reclassify", action="store_true", help="statements: classify every selected work again, also one checked")
    for role in review.run.ROLES:
        default = review.run.DEFAULT_MODELS[role]
        run.add_argument(
            f"--{role}",
            type=_model,
            default=default,
            help=f"MODEL:EFFORT (default {default.model}:{default.effort}); a resume applies it to every group whose worker stage is not recorded",
        )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the subcommand and return the exit status: 1 when a run stopped a group."""
    args = _arguments(argv)
    if args.command == "apply":
        review.apply.apply(args.project, args.run, args.cache)
    elif args.command == "recover":
        review.apply.recover(args.project, args.run)
    else:
        models = {role: getattr(args, role) for role in review.run.ROLES}
        result = review.run.run(
            args.project,
            args.run,
            args.cache,
            works=args.works,
            group_size=args.group_size,
            parallel=args.parallel,
            attempts=args.attempts,
            timeout_min=args.timeout_min,
            models=models,
            items=args.items,
            rescreen=args.rescreen if args.rescreen is not None else args.rescreen_all,
            search_run=args.search_run,
            reclassify=args.reclassify,
        )
        print(result.report)
        for group, reason in result.stopped.items():
            print(f"stopped {group}: {reason}", file=sys.stderr)
        return 1 if result.stopped else 0
    print(args.run / review.apply.REPORT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
