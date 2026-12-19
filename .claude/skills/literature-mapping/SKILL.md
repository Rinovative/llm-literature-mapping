---
name: literature-mapping
description: Operate llm-literature-mapping for a literature project - import the user's PDFs, search and screen candidates, fetch open-access PDFs, review statements and title pages, and build the outputs - through the `llm-literature-mapping` subcommands. Use when the user asks to start, continue or deliver a literature project with this tool.
---

# Operating a literature project

You operate the tool; the user tells you what they want and decides scope, criteria and outputs. Every mechanical step is a subcommand of `llm-literature-mapping` (help: `llm-literature-mapping <command> --help`); you decide between the steps. Read `AGENTS.md` first, and on ICE `ice/AGENTS.md`, which says where each command runs.

Rules:
- Never edit a project's records, PDFs, reports, candidates or a review run's files by hand; only the commands write them. You may write command inputs, such as a search plan.
- Keep your output short: a command prints counts, a decision or refusal, and a report path; read the details in the project's `reports/` or the run's report only when you need them.
- A command is repeatable: to resume, repeat the same invocation; a refusal names its reason and remedy.
- Mention quota once at the start, and only when the work is substantial (many works to review or screen).

Commands marked *planned* do not exist yet; say so instead of improvising them.

1. **Open or create.** *Planned:* `init` creates a project folder and `status` names the next runnable command or the blocking condition. Until then, work in an existing project folder. Ask the user for their PDFs, for missing inclusion criteria, for permission to search and for the outputs they want.
2. **Process the supplied PDFs first.** `llm-literature-mapping import --project P --cache C [PATH ...]` on the inbox or the given paths. If `reports/import.md` lists a text recovery, run its command (`llm-literature-mapping review recover-texts --cache C/pages <staged PDF> ...`; on ICE `ice/recover_texts.py` in a Slurm job step), then run the import again as the report says. For the legacy cutover of projects A and B, follow the order in `docs/PLAN.md` section 4.3 (identification, text recovery, metadata review, one-time re-key with `scripts/migration/rekey_project.py`, statement review).
3. **Search on request, if the project allows it.** Draft a query plan and run `llm-literature-mapping search --project P --plan FILE --run Q --cache C`. Screen its hits with `llm-literature-mapping screen run --project P --run R --cache C --search-run Q`, then apply the screening with `llm-literature-mapping review apply --project P --run R --cache C`. The next snowball round is `llm-literature-mapping search --project P --after-screening R --run Q2 --cache C`; screen it the same way. Then `llm-literature-mapping fetch --project P` and the import command in `reports/fetch.md`; ask the user to put the remaining PDFs into the inbox.
4. **Review the filed works.** `llm-literature-mapping review run --project P --run R --cache C` for the statements (`--items metadata` for the title-page check), then `llm-literature-mapping review apply --project P --run R --cache C`. The statement pass also classifies the works against the project's area and method lists; install a vocabulary the user approved with the repository utility `uv run --locked python scripts/install_vocabulary.py --project P --vocabulary FILE` (on ICE with the interpreter `ice/AGENTS.md` names instead of `uv run`). A pending apply of any run, a screening run included, is completed with `llm-literature-mapping review recover --project P --run R`. Existing records with accepted DOI proposals: `llm-literature-mapping review identify --project P --cache C --proposals FILE`. Statements that stay unverified stay visibly marked; never hide them.
5. **Check and deliver.** *Planned:* `check` (project integrity, the D6 path budget of share packages) and `build` (the selected outputs with the check report). Until then, run the repository utilities from the checkout in its locked environment: `uv run --locked python scripts/build_xlsx.py --project P --cache C --out FILE` for the workbook, likewise the graph utilities in `scripts/migration/`; on ICE use the interpreter `ice/AGENTS.md` names instead of `uv run`.
6. **Report.** Tell the user what changed, what needs their decision, and where the reports are.
