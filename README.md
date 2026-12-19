# LLM Literature Mapping

### *Research tooling – MSE Data Science, 2026*

**Program:** MSE Data Science  
**Institution:** OST – Eastern Switzerland University of Applied Sciences  
**Period:** since December 2026  
**Author:** Rino M. Albertin

---

## 📌 Project Overview

Literature reviews for research projects need more than a citation graph: they need to show which methods answer which question, how each work implements them, and where in the paper the evidence stands. Earlier literature packages kept a graph, an Excel inventory and a slide deck side by side, maintained by hand and drifting apart.

This project builds an agent-operated pipeline in which an AI agent starts from the PDFs a user already has or searches scholarly APIs and obtains open-access PDFs, records each work against a structured taxonomy

> guiding question → method group → building block → implementation → work

with page, place and a verified supporting quote for every statement, and renders one dataset into up to three views: an interactive literature network (HTML), a literature inventory (xlsx) and a literature overview (pptx). Automated checks carry the review: quotes are verified against the PDF text, unverified content is marked in every output, and each build writes a short check report.

**Status:** setup. The command `llm-literature-mapping` runs the steps `import`, `search`, `screen`, `fetch` and `review`; `init`, `status`, `build` and `check` are planned. Implemented so far: the deterministic map layout (`llm_literature_mapping/layout/`) and the revision of a legacy literature-network page (`llm_literature_mapping/outputs/`, run by `scripts/migration/revise_legacy_graph.py`), which embeds that layout and rebuilds the architecture tab's stages and lane diagram from a project's data document. Two browser steps belong to it: `scripts/migration/export_legacy_layout.py` measures a legacy page in Chromium and writes the layout input, and `scripts/migration/check_legacy_graph.py` checks a revised page at three widths in light and dark mode and saves screenshots. The data model of a literature project (`llm_literature_mapping/project/`), the quote verification against PDF text (`llm_literature_mapping/evidence/`) and the migration of a legacy project into that model with a contradiction report (`llm_literature_mapping/migration/`, run by `scripts/migration/migrate_legacy_project.py --config <yaml> --out <new folder>`) are built as well. The quote back-fill of legacy statements (`llm_literature_mapping/review/`, run by `llm-literature-mapping review run|apply`) lets a worker and a checker (by default of another model family) record the quotes, an arbiter settle their disagreements, and checks the result against the PDF before it writes their locators. The judgement extraction of new works goes through the same review pass: an agent records implementations, result, limit, scope, conserved-quantity codes and typed relations, and code checks every item against the vocabulary and the PDF before it is written; the same pass classifies each work without a current checked classification (`--reclassify` every selected one): worker, checker and arbiter of two different models decide its whole bundle (tier, cluster, further clusters, method tags, area, contribution type, method, the method's own name with a quote the code verifies, core) against the project's area and method lists, which `scripts/install_vocabulary.py --project <folder> --vocabulary <approved file>` installs (an entry it no longer names stays valid as retired); a new list entry needs the worker's mark and the checker's explicit agreement, and the outputs label every work whose classification is not checked. What the agent steps share (folder containment, PDF page texts, the page file and the quote locator) lives in `llm_literature_mapping/extraction/`. The identification of works (`llm_literature_mapping/sources/`, run by `llm-literature-mapping review identify`) looks works up in OpenAlex and Crossref, replaces the bibliographic fields with the cleaned, non-blank source values on a work's first identification, only with identity evidence (a filed PDF with text decides; a filed PDF without usable text leaves a work unresolved on its first identification until OCR supplies its text; without either, the record's DOI or an agreeing title search), and reports later differences without applying them, adds the citation edges between works of the project and checks that each PDF belongs to its work. `llm-literature-mapping review recover-texts` recovers by OCR (RapidOCR), on ICE in a Slurm job, the text of PDFs without a usable text layer (none, as in a scan, or a garbled one). The review runner (`llm_literature_mapping/review/`, run by `llm-literature-mapping review run`) checks the statements of works and, as a pass of its own (`--items metadata`), each work's title-page bibliography against its PDF, and applies the results; a third pass (`--items screening`, also run as `llm-literature-mapping screen run`) checks the search's candidates against the inclusion criteria on their abstracts and applies its decisions to `candidates/`. The search (`llm_literature_mapping/sources/`, run by `llm-literature-mapping search`) goes in rounds with screening in between: a query run from an accepted plan records the query hits and seeds, each run's hits are screened on their own (`llm-literature-mapping screen run --search-run <search run>`, the candidates that most includes cite first), and after each applied screening a snowball round (`--after-screening <screening run>`) follows the search run that screening covered and expands only the screened includes over their references and citations, at most `search.depth` rounds; `scripts/recall_test.py` scores such a chain against reference project A (D1). A one-time re-key (`scripts/migration/rekey_project.py --project <folder> --out <new folder> --cache <page-text folder>`) then copies a migrated project into a new folder in which every work whose bibliography is checked gets its final key and PDF name by D6; every other work keeps its key and PDF name, with the reason in `reports/rekey.md`. Two generators render a migrated project: `scripts/build_xlsx.py` writes the workbook, and `scripts/migration/build_legacy_graph.py` writes the records into the revised legacy page and, on a migration snapshot (no review check or change yet), explains every difference to the page's own data by a named rule; both mark unverified statements and the title of every work whose bibliography is not checked, and list those works, and every work whose classification is not checked, with the reason; a title whose bibliography the agents verified on the title-page images, where the code could not decide, carries its own mark (verified by agent), apart from one evidenced by code. The order for a migrated project is: identification → text recovery in Slurm where needed → identification again and handling of the identity proposals → title-page check `run` and `apply` → re-key into a new folder → statement review there. New PDFs, from the inbox or fetched, enter a re-keyed project through `llm-literature-mapping import --project <folder> --cache <cache folder> [<PDF or folder> ...]` on the login node: a PDF of a work without PDF is attached to it, every other one is staged outside the project, identified by its own DOI or by the DOI of a checked identity proposal, title-page checked and only then filed under its final key and PDF name next to the existing reservations, with its original path in `reports/pdf_sources.tsv`; a candidate that does not get there stays pending in the intake with its reason in `reports/import.md`, and a later import without a PDF argument retries it, as does one that gives its PDF; an import that gives only other PDFs makes no identification request and no agent call for it, but still attaches a retained identified PDF to its work without PDF (or reports the holder's conflict) and still publishes a ready one; one without a usable text layer (`OCR pending`) is retried after the text recovery in a Slurm job step that the report names. A PDF whose attachment to its work fails is kept in the intake as well, and a later import attaches it without agent calls. The goal, the binding requirements, the agreed concept and the phases are in [docs/PLAN.md](docs/PLAN.md).

## ⚙️ Setup

The tool is one installation, separate from the literature projects it works on: each project is a folder of its own, which every command takes as `--project` (docs/PLAN.md section 4.2). Install the command `llm-literature-mapping` with Python 3.12 and uv from a checkout:

```bash
uv tool install .
llm-literature-mapping --help
```

An agent operates the tool through its subcommands, following `AGENTS.md` and the skill `.claude/skills/literature-mapping/SKILL.md`:

| Command | Step |
| --- | --- |
| `import` | import PDFs that no work names: attach each to its work or stage, check and file it as a new work |
| `search` | a query run from an accepted plan (`--plan`) or a snowball round after a screening (`--after-screening`) in OpenAlex |
| `screen run` | screening of the search's candidates against the inclusion criteria, applied and recovered by `review apply\|recover` |
| `fetch` | open-access PDFs of the included candidates, with the import command and the list of PDFs to obtain by hand |
| `review run\|apply\|recover` | review of statements or (`--items metadata`) title pages by worker, checker and arbiter; the apply and recovery of every review run, a screening run included |
| `review identify` | identification of a project's works in OpenAlex and Crossref |
| `review recover-texts` | OCR of PDFs without a usable text layer (RapidOCR) into a page-text cache |

`init`, `status`, `build` and `check` are planned. Until `build` exists, `scripts/build_xlsx.py` writes the workbook and `scripts/migration/` holds the utilities of the legacy cutover (migration, re-key and the legacy graph page). These utilities are not part of the installed command; run them from the checkout in its locked environment:

```bash
uv run --locked python scripts/build_xlsx.py --project P --cache C --out FILE
```

The tool runs on Linux, and on Windows through WSL with the project folders inside the WSL file system (not tested there); macOS is not supported yet. The project lock needs a local Linux file system (`common.locks.LOCAL_TYPES`): a writer on another node of a network file system is not excluded, and a project folder on a Windows drive under `/mnt/` is refused.

### ICE

On the OST ICE cluster the checkout `repo/` has the sibling folders `../storage` for durable files (PDFs, handed-over packages, literature projects, built outputs) and `../runtime` for the Python environment, caches, logs and API keys; `ice/AGENTS.md` holds the site rules for agents.

The Python 3.12 environment `../runtime/venvs/native` is built from `pyproject.toml` and `uv.lock` with the command below. It requires the sibling folder `../runtime` to exist already and uv 0.11.7, either as `../runtime/bin/uv` or as the ICE installation `/zfspool/software/uv/uv`, which the script copies there on first use. It runs only inside a Slurm job on a compute node, from a batch script or as an srun step (2 CPUs and 4 GB suffice); the script refuses to run outside a Slurm job and in an `salloc` shell on the login node.

```bash
ice/provision_native.sh
```

After a change of the dependencies in `pyproject.toml`, add `--lock` to re-resolve `uv.lock` first. On ICE the repository utilities run with this environment's interpreter instead of `uv run`, for example `../runtime/venvs/native/bin/python scripts/build_xlsx.py --project P --cache C --out FILE`.

`import`, `search`, `fetch`, `review run|apply|recover|identify` and `screen run` run on the login node, never through Slurm: they call the scholarly APIs and the agent CLIs, and the project lock does not exclude a writer on a compute node, which sees the project over NFS. The vocabulary installation, the re-key (which locks the project it copies) and a workbook build whose output lies inside a project folder take the same lock and run on the login node too; page-text caches lie outside every project folder. The OCR runs only in a Slurm job step, through `python ice/recover_texts.py --cache <page-text folder> <PDF> ...`, which refuses elsewhere.

The browser steps use playwright 1.49.1 (development dependency) with its Chromium build. Install it once inside a Slurm job with `PLAYWRIGHT_BROWSERS_PATH` pointing to `../runtime/playwright` (as an absolute path) and `../runtime/venvs/native/bin/python -m playwright install chromium`, and set the same variable in every job that runs a browser step or the browser tests. Without the variable, playwright uses its default browser folder.

## 📂 Repository Structure

```text
.
├── .github/workflows/quality.yml   # CI: refuses PDF, xlsx, pptx, env and secrets paths in the history; lint, format, type checks, tests
├── .claude/skills/literature-mapping/SKILL.md  # the agent's workflow through the commands
├── AGENTS.md                       # project boundaries, authority and invariants for agents
├── docs/PLAN.md                    # goal, binding requirements, agreed concept, phases, open points
├── ice/                            # ICE deployment: site rules, provisioning, Slurm-guarded OCR launcher
│   ├── AGENTS.md                   # login-node and Slurm placement, environment, caches and secrets on ICE
│   ├── provision_native.sh         # builds the locked environment inside Slurm
│   └── recover_texts.py            # runs `review recover-texts` only inside a Slurm job step
├── llm_literature_mapping/         # importable package
│   ├── cli/                        # the command `llm-literature-mapping` and its subcommands
│   ├── common/                     # shared file infrastructure: atomic publication of new text and bytes files, project locks
│   ├── evidence/                   # quote verification against the text layer of a PDF, OCR of pages without one (PLAN 4.5)
│   ├── extraction/                 # inputs the agent steps share: page file, PDF page texts, quote locator (PLAN 4.3)
│   ├── layout/                     # deterministic map layout of a literature graph (PLAN 4.7)
│   ├── migration/                  # legacy readers and migration into the data model with contradiction report (PLAN 4.8)
│   ├── outputs/                    # legacy-page revision and bridge, xlsx workbook, browser steps (PLAN 4.6, 4.11)
│   ├── project/                    # data model, work keys, checks, store and re-key of a literature project (PLAN 4.2, 4.4)
│   ├── review/                     # review by worker, checker and arbiter against the PDFs: stages, gate, apply, runner (PLAN 4.3)
│   └── sources/                    # OpenAlex and Crossref lookups, identification, search, fetch and import (PLAN 4.3)
├── scripts/
│   ├── build_xlsx.py               # writes the xlsx workbook of a project
│   ├── install_vocabulary.py       # installs an approved area and method vocabulary into a project, under the project lock
│   ├── recall_test.py              # exports the reference of project A and scores a search chain against it (D1)
│   └── migration/                  # utilities of the legacy cutover of projects A and B
│       ├── build_legacy_graph.py   # writes a migrated project's records into the revised legacy page, with round-trip report
│       ├── check_legacy_graph.py   # checks a page in Chromium: page errors, compact view, stages, screenshots (Slurm)
│       ├── export_legacy_layout.py # writes the layout input of a legacy page, measured in Chromium (Slurm)
│       ├── migrate_legacy_project.py  # migrates a legacy project into a new, validated project folder with its report
│       ├── rekey_project.py        # one-time copy of a migrated project with final keys and PDF names for checked works (D6)
│       └── revise_legacy_graph.py  # revises a legacy literature-network page into a new file (run inside Slurm)
├── tests/                          # unit tests and the D7 layout fixtures of both literature projects
├── pyproject.toml                  # dependencies, the command entry point and tool configuration
└── uv.lock                         # locked dependency versions
```
