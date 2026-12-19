"""Run, apply or recover a review run of a literature project: `review run|apply|recover` and `screen run`.

Responsibilities:
  - Add the arguments of `run`, `apply` or `recover` and their handlers to the parser `cli_main` gives, for `review` or,
    with the screening pass fixed, `run` for `screen`
  - Call `review.run.run`, `review.apply.apply` or `review.apply.recover`, print the path of the run's report or of
    the published apply report, and the stopped groups of a run on stderr

Design principles:
  - Thin orchestration: planning, agent calls, resume, apply and recovery live in `llm_literature_mapping.review`
  - `screen run` is `review run --items screening` without `--items` and `--works`; `--cache` stays required, though
    the screening pass does not read it
  - One apply and one recovery for every pass: `review apply|recover` take the pass from the run's saved plan, which
    they check under the run's locks, so a screening run has no `screen` variant of them

This module does NOT:
  - Decide anything about groups, stages, attempts or outcomes

Notes:
  Usage:
    llm-literature-mapping review run --project P --run R --cache C [--works K ...] [--group-size N] [--parallel N]
    [--attempts N] [--timeout-min N] [--worker M:E] [--checker M:E] [--arbiter M:E] [--items statements|metadata]
    [--reclassify] (statements only)
    llm-literature-mapping screen run --project P --run R --cache C [--rescreen-all | --rescreen ID ...]
    [--search-run Q] [--group-size N] [--parallel N] [--attempts N] [--timeout-min N] [--worker M:E] [--checker M:E]
    [--arbiter M:E] (--search-run not with --rescreen)
    llm-literature-mapping review apply --project P --run R --cache C  (the pass comes from the run's plan)
    llm-literature-mapping review recover --project P --run R
  Exit status: `run` 1 when it stopped a group, else 0; `apply` and `recover` 0, an error of the operation reaches the
  interpreter.

"""

import argparse
import sys
from pathlib import Path

from llm_literature_mapping import review

ACTIONS = {
    "run": "run or resume every group of the run",
    "apply": "apply the run's accepted outcomes to the project",
    "recover": "complete an apply a crash interrupted",
}


def _model(text: str) -> review.model.ModelConfig:
    name, _, effort = text.rpartition(":")
    if not name or not effort:
        msg = f"{text!r} is no MODEL:EFFORT"
        raise argparse.ArgumentTypeError(msg)
    return review.model.ModelConfig(model=name, effort=effort)


def _run_arguments(parser: argparse.ArgumentParser, *, screening: bool) -> None:
    """Add the options of `run`; `screen run` fixes the screening pass, selects no works and classifies none."""
    if screening:
        parser.set_defaults(items="screening", works=None, reclassify=False)
    else:
        parser.add_argument("--works", nargs="+", help="work keys in group order (default: every work of the project in key order)")
    parser.add_argument(
        "--group-size",
        type=int,
        help=f"works per group (default and maximum {review.run.MAX_GROUP_SIZE}; screening: default {review.run.SCREENING_GROUP_SIZE},"
        f" maximum {review.run.MAX_SCREENING_GROUP_SIZE})",
    )
    parser.add_argument("--parallel", type=int, default=2, help="agent calls at once (default 2)")
    parser.add_argument("--attempts", type=int, default=2, help="attempts per stage before a group stops (default 2)")
    parser.add_argument("--timeout-min", type=float, default=60, help="time limit per agent call in minutes (default 60)")
    if not screening:
        parser.add_argument(
            "--items", choices=["statements", "metadata", "screening"], default="statements", help="what the run reviews (default statements)"
        )
    rescreen = parser.add_mutually_exclusive_group()
    rescreen.add_argument("--rescreen-all", action="store_true", help="screening: also candidates decided under the current criteria")
    rescreen.add_argument("--rescreen", nargs="+", metavar="ID", help="screening: exactly these candidates, in this order")
    parser.add_argument("--search-run", metavar="Q", help="screening: only the hits of complete search run Q, the most supported first")
    if not screening:
        parser.add_argument("--reclassify", action="store_true", help="statements: classify every selected work again, also one checked")
    for role in review.run.ROLES:
        default = review.run.DEFAULT_MODELS[role]
        parser.add_argument(
            f"--{role}",
            type=_model,
            default=default,
            help=f"MODEL:EFFORT (default {default.model}:{default.effort}); a resume applies it to every group whose worker stage is not recorded",
        )


def add_arguments(parser: argparse.ArgumentParser, action: str, *, screening: bool) -> None:
    """Add the arguments of `action` (`run`, `apply` or `recover`) and its handler to `parser`; `screening` fixes the pass of `run`."""
    parser.add_argument("--project", type=Path, required=True, help="project folder")
    parser.add_argument("--run", type=Path, required=True, help="run folder outside every project")
    if action != "recover":
        parser.add_argument("--cache", type=Path, required=True, help="page-text cache folder outside every project")
    if action == "run":
        _run_arguments(parser, screening=screening)
    handlers = {"run": _run, "apply": _apply, "recover": _recover}
    parser.set_defaults(handler=handlers[action])


def _run(args: argparse.Namespace) -> int:
    """Run or resume the review run and print its report path; return 1 when a group stopped."""
    models: dict[str, review.model.ModelConfig] = {role: getattr(args, role) for role in review.run.ROLES}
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


def _apply(args: argparse.Namespace) -> int:
    """Apply the run and print the path of its apply report."""
    review.apply.apply(args.project, args.run, args.cache)
    print(args.run / review.apply.REPORT)
    return 0


def _recover(args: argparse.Namespace) -> int:
    """Complete the run's interrupted apply and print the path of its apply report."""
    review.apply.recover(args.project, args.run)
    print(args.run / review.apply.REPORT)
    return 0
