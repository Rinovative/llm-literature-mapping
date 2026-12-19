# LLM Literature Mapping

### *Research tooling – MSE Data Science, 2026*

**Program:** MSE Data Science  
**Institution:** OST – Eastern Switzerland University of Applied Sciences  
**Period:** since December 2026  
**Author:** Rino M. Albertin

---

## 📌 Project Overview

Literature reviews for research projects need more than a citation graph: they need to show which methods answer which question, how each work implements them, and where in the paper the evidence stands. Earlier literature packages kept a graph, an Excel inventory and a slide deck side by side, maintained by hand and drifting apart.

This project is a toolbox for an AI agent that works with the user in a chat: the chat of an ordinary assistant, with extra tools, so that tokens are saved and things are created and filed cleanly and to a standard. The agent starts from the PDFs a user already has or from its own search, does the judgment work (which works matter, how each is classified, what each statement says) and files its findings through one command, `store`, into one structure

> guiding question → method group → building block → implementation → work

with page, place and a supporting quote for every statement. The tool takes over the mechanical work wherever code does it cleanly: search in OpenAlex, open-access PDFs, page texts, metadata from OpenAlex and Crossref as these give it, quote pages, keys and outputs. One template renders every literature project into the same three views: an interactive literature network (HTML), a literature inventory (xlsx) and a literature overview (pptx).

Agents carry the quality in one pass per work. The code checks only what it can check cheaply and unambiguously: a quote stands verbatim in the PDF text (and the page where it stands is recorded), a PDF's title stands on its first pages (`import` and `fetch` leave a PDF with another title unfiled; `store` files it and prints a warning, since it trusts the agent). What it cannot confirm is marked «ungeprüft» (unverified) in all three outputs (REFERENCE.md section 7). The outputs are a first overview, not a citation basis: before works go into a paper, they are checked with external tools and by hand.

The user decides order and scope in the chat; the tool is a toolbox, and no command enforces an order. The agent tells the user which tool step it uses and why, and how it splits the work across agents. The terms, the binding requirements (D1–D11) and the contracts of the project folders, commands, data model, outputs, map layout and recall test are in [REFERENCE.md](plugins/literature-mapping/skills/literature-mapping/REFERENCE.md), beside the skill.

**Status:** built and in use on the two reference projects. Built: the commands below; the data model, work keys, the new-project template and the `store` update (`llm_literature_mapping/project/`); quote verification against PDF text (`llm_literature_mapping/evidence/`); the deterministic map layout (`llm_literature_mapping/layout/`); the one output template for network page, workbook and deck with the «ungeprüft» marking, the project status, the `.bib` of every build with its cut to a paper's citations, and the optional architecture tab of the page (`llm_literature_mapping/outputs/`, `llm_literature_mapping/project/project_architecture.py`); the migration of a legacy project into the data model with a contradiction report (`llm_literature_mapping/migration/`) and its one-time re-key; and the revision of a legacy literature-network page with its browser steps (`llm_literature_mapping/outputs/`, `scripts/migration/`).

## ⚙️ Use

The tool is one installation, separate from the literature projects it works on: each project is a folder of its own, which every command that works on a project takes as `--project`; `recover-texts` takes a page-text cache and PDFs instead (REFERENCE.md sections 3 and 4). You work with it through Claude Code and the plugin of this repository, which brings the skill with everything the agent needs.

**What you need:** Linux or WSL, [Claude Code](https://claude.com/claude-code), access to this repository while it is private (the commands below use your GitHub credentials) and, optionally, a free OpenAlex API key.

**Installation**, once, in the workspace folder where you start every literature session:

```bash
mkdir ~/literatur && cd ~/literatur
claude plugin marketplace add Rinovative/llm-literature-mapping --scope project && claude plugin install literature-mapping --scope project
```

Then start `claude` in that folder. On first use the agent checks `llm-literature-mapping --version` and, after your yes, installs the command from the matching release tag with uv (uv fetches Python 3.12 itself). To have the plugin in every folder, use `--scope user` instead of `--scope project`. On ICE the agent follows the site rules of the skill, `sites/ice.md`.

**The workspace** is the folder you start in:

```text
~/literatur/
├── .cache/            # one cache for all projects: API answers and page texts, outside every project; the agent creates it
├── .secrets/api.env   # optional: OPENALEX_API_KEY=<your key>, never printed or copied by the agent
└── <project>/         # one folder per literature project, created by init (layout below)
```

A free OpenAlex key is recommended: without one OpenAlex serves only the first page of each query or citation list, so the agent sets `pages_per_query` and `citation_pages_per_parent` to 1 in the project's `project.yaml`.

**Updates:** a new version of the tool is a new release tag `v<version>`; a release is available once its plugin files are on the repository's default branch, since the marketplace is added without a ref. `claude plugin update literature-mapping` brings the skill of the newest release; the skill names the version it belongs to, and when the installed command reports another one the agent offers to install the matching one.

### Working with the agent

You do not run the commands yourself. Open a session in the workspace and describe the project: its topic and language, and what you already have, an idea, an earlier conversation, a list of works or PDFs. The agent creates the project folder with `init`, talks the scope through with you in rounds, searches and files works, and builds the outputs; it names each tool step it uses and asks you at every open choice with a recommendation. A first message could read (the parts in angle brackets are yours to fill in):

```text
Start a new literature project on <topic>, in German.
Continue from our earlier conversation in <conversation>.jsonl.
```

The outputs land in the project's `outputs/` and the check report of each build in `reports/`; `status` shows what is still open.

| Command | Step |
| --- | --- |
| `init` | `--project P --title T --language de\|en`: a new project folder from the one template (`project.yaml` with all three outputs and search allowed, empty taxonomy files, the empty working folders) |
| `install-vocabulary` | `--project P --vocabulary FILE`: installs an approved area and method list (`areas:` and `methods:`, each a list of `{name, description}`) into the project's `taxonomy/`, under the project lock; an entry the file no longer names stays retired; `store` needs the lists before it accepts a new area or method |
| `status` | `--project P`: checks a project (an invalid one is reported with every error, exit 1) and prints what is filled and what is still open: works with and without PDF, excluded works, resources, evidence items by status, and the counts of works whose bibliography was not found, of stored classifications the project would refuse and of core works without slide texts (each with its keys), of candidates and of PDFs waiting in `inbox/` and `fetched/` (counts only); read only |
| `import` | PDFs from the inbox, `fetched/` or given paths: attached to the work their own DOI identifies, filed as a new work, or left with the reason in `reports/import.md` |
| `search` | OpenAlex: `--query TEXT` pages or `--snowball [ID ...]` over references and citations; hits go to the candidate list `candidates/`, a report to `reports/` |
| `fetch` | open-access PDFs of named candidates or of works without PDF into `fetched/` |
| `store` | the agent's findings from YAML files: new works, classification, display, statements with quotes, implementations, relations, matrix, links and exclusions (excluded works leave all three outputs); a PDF can be filed with a new work or attached to an existing one without PDF; validated all or nothing, ids, keys and quote pages by code |
| `build` | `--project P --cache C [--date YYYY-MM-DD]`: the outputs the project lists, from one template: the literature-network page (HTML), the workbook (xlsx) and the deck (pptx), each dark unless `light_outputs` in `project.yaml` names it, the deck on the project's slide template of its theme when `slide_templates` names one, as new files `outputs/<name>_<YYYY-MM-DD_HHMM>.html\|xlsx\|pptx` that never replace a file; on every build, whatever the project lists, the BibTeX file `outputs/<name>_<YYYY-MM-DD_HHMM>.bib` of every shown work under its work key (UTF-8, for biber, BibTeX, Citavi and Zotero), with the publication data as the databases gave it; and the short check report `reports/build-<YYYY-MM-DD_HHMM>.md` (counts, open items, up to 10 statements to check against the PDF, the works without publication data, on the `@misc` fallback or from OpenAlex alone, works new or changed since the previous report); every item the code could not confirm is marked «ungeprüft» (REFERENCE.md section 7) |
| `recover-texts` | repair or OCR (RapidOCR) of PDFs without a usable text layer into the page-text cache |
| `bib-refresh` | `--project P --cache C [--env-file F]`: refreshes the publication data (container, volume, issue, pages, article number, publisher) of every work from Crossref and OpenAlex by its stored DOI or OpenAlex id, under the project lock |
| `bib-subset` | `--project P FULL.bib PAPER.aux\|PAPER.tex\|KEYS.txt`: the entries of a built `.bib` that a paper cites (BibTeX or biblatex `.aux`, the `\cite` family of a `.tex` with its `\input` and `\include` files, or a list of keys), copied verbatim into the new file `outputs/<full-stem>-<input-stem>-cited_<YYYY-MM-DD_HHMM>.bib`; unknown keys are listed on stderr (exit 1, the known ones written), a wildcard (`\nocite{*}`) is refused |

There is no separate project check: `status` reports an invalid project first. `llm-literature-mapping --version` prints the installed version.

The `store` file format (works by `key` or `new`, sections, statements with quotes, slide texts, exclusions) is in REFERENCE.md section 5; the skill has an example.

A literature project is a folder, created by `init`:

```text
<project folder>/
├── project.yaml   # name, title, language, outputs, light outputs (all others dark), slide templates, search allowed, inclusion criteria, exclusions, tiers, matrix columns, presentation (deck grouping, overview columns of deck and workbook, start colouring of the page)
├── taxonomy/      # guiding questions, topic clusters, method groups, building blocks, area and method lists (filled after init)
├── works/         # one YAML record per work
├── resources/     # datasets, software, benchmarks, industrial products
├── candidates/    # works a search found, one YAML per OpenAlex id, and exclusions.yaml
├── inbox/         # PDFs the user adds (never in Git)
├── fetched/       # open-access PDFs the fetch downloaded (never in Git)
├── pdfs/          # filed PDFs, flat, named by key (never in Git)
├── reports/       # reports of the commands
├── outputs/       # built outputs <name>_<YYYY-MM-DD_HHMM>.html|xlsx|pptx|bib and bib-subset files (never in Git)
├── architecture.json  # optional, never written by init: modules, sections, development stages and data flows; adds the tab «Architektur» to the page
└── architecture/  # with it: lanes.svg (the lower lane diagram) and the stage figures architecture.json names
```

The tool runs on Linux, and on Windows through WSL with the project folders inside the WSL file system (not tested there); macOS is not supported yet. The project lock needs a local Linux file system (the allowlist `LOCAL_TYPES` in `llm_literature_mapping/common/common_locks.py`): a writer on another node of a network file system is not excluded, and a project folder on a Windows drive under `/mnt/` is refused.

## 🛠️ Develop

**Checkout.** To work on the code, install the command from a checkout with Python 3.12 and uv, and read `AGENTS.md`, which holds the boundaries and invariants for agents working on the code:

```bash
uv tool install .
llm-literature-mapping --help
```

If the shell does not find the command, run `uv tool update-shell` once and open a new shell.

**Releases.** A release is a Git tag `v<version>` whose version equals `version` in `pyproject.toml` and in `plugins/literature-mapping/.claude-plugin/plugin.json`; the skill names the same version, and the agent installs the command from that tag. `tests/test_cli_release.py` checks that they agree. Release steps, in this order: set the same version in `pyproject.toml`, `plugin.json`, the skill's version sentence and the two install commands (`SKILL.md`, `sites/ice.md`); bring that commit to the default branch; tag it `v<version>`; push the branch and the tag in one atomic push (`git push --atomic origin <default branch> v<version>`), so the skill never names a missing tag.

**Repository utilities.** The scripts in `scripts/` are not part of the installed command: `scripts/recall_test.py` runs the recall test (REFERENCE.md section 9) and `scripts/migration/` holds the utilities of the legacy cutover of projects A and B. Run them from the checkout in its locked environment and read their options with `--help`:

```bash
uv run --locked python scripts/recall_test.py --help
```

### ICE

The rules for users of the installed command (which commands run on the login node and why, how the OCR and the installation run in Slurm) are in `plugins/literature-mapping/skills/literature-mapping/sites/ice.md`, the one place for them. For development, the checkout `repo/` has the sibling folders `../storage` for durable files (PDFs, handed-over packages, literature projects, built outputs) and `../runtime` for the Python environment, caches, logs and API keys; `ice/AGENTS.md` holds the developers' site rules.

The Python 3.12 environment `../runtime/venvs/native` is built from `pyproject.toml` and `uv.lock` with the command below. It requires the sibling folder `../runtime` to exist already and uv 0.11.7, either as `../runtime/bin/uv` or as the ICE installation `/zfspool/software/uv/uv`, which the script copies there on first use. It runs only inside a Slurm job on a compute node, from a batch script or as an srun step (2 CPUs and 4 GB suffice); the script refuses to run outside a Slurm job and in an `salloc` shell on the login node.

```bash
ice/provision_native.sh
```

After a change of the dependencies in `pyproject.toml`, add `--lock` to re-resolve `uv.lock` first. On ICE the repository utilities run with this environment's interpreter instead of `uv run`, for example `../runtime/venvs/native/bin/python scripts/recall_test.py --help`.

Which project commands run on the login node and why is in `sites/ice.md`; the re-key of a migrated project takes the same project lock and runs on the login node too. The OCR and the test suites run only in Slurm; from a checkout the OCR runs through `python ice/recover_texts.py --cache <page-text folder> <PDF> ...` in a job step, which refuses elsewhere.

The browser steps use playwright 1.49.1 (development dependency) with its Chromium build. Install it once inside a Slurm job with `PLAYWRIGHT_BROWSERS_PATH` pointing to `../runtime/playwright` (as an absolute path) and `../runtime/venvs/native/bin/python -m playwright install chromium`, and set the same variable in every job that runs a browser step or the browser tests. Without the variable, playwright uses its default browser folder.

## 📂 Repository Structure

```text
.
├── .github/workflows/quality.yml   # CI: refuses PDF, xlsx, pptx, env and secrets paths in the history; lint, format, type checks, tests
├── .claude-plugin/
│   └── marketplace.json            # the plugin marketplace of this repository
├── plugins/literature-mapping/     # the Claude Code plugin: the skill with everything the agent needs
│   ├── .claude-plugin/plugin.json  # plugin manifest (name, version)
│   └── skills/literature-mapping/
│       ├── SKILL.md                # the agent's guide to the toolbox
│       ├── REFERENCE.md            # terms, binding requirements D1–D11, contracts of folders, commands, data model, outputs, layout, recall test, legacy cutover
│       └── sites/ice.md            # where the commands run on the OST ICE cluster
├── AGENTS.md                       # project boundaries, authority and invariants for agents working on the code
├── ice/                            # ICE deployment: site rules, provisioning, Slurm-guarded OCR launcher
│   ├── AGENTS.md                   # developers' ICE notes: folders, environment, browser steps, caches and secrets
│   ├── provision_native.sh         # builds the locked environment inside Slurm
│   └── recover_texts.py            # runs `recover-texts` only inside a Slurm job step
├── llm_literature_mapping/         # importable package
│   ├── cli/                        # the command `llm-literature-mapping` and its subcommands
│   ├── common/                     # shared file infrastructure: atomic publication of new text and bytes files, project locks
│   ├── evidence/                   # quote verification against the text layer of a PDF, OCR of pages without one, figure crops (REFERENCE.md section 6)
│   ├── extraction/                 # PDF page texts and the quote locator the commands share (REFERENCE.md section 6)
│   ├── layout/                     # deterministic map layout of a literature graph (REFERENCE.md section 8)
│   ├── migration/                  # legacy readers and migration into the data model with contradiction report (REFERENCE.md section 10)
│   ├── outputs/                    # the one template (network page, workbook, deck), the `.bib` and `bib-subset`, the «ungeprüft» rule, `status` and `build`; legacy-page revision and browser steps (REFERENCE.md sections 7, 10)
│   ├── project/                    # data model, work keys, candidate list, new-project template, `store` update and re-key of a literature project (REFERENCE.md sections 3, 5)
│   └── sources/                    # OpenAlex and Crossref lookups, search, fetch and import (REFERENCE.md section 4)
├── scripts/
│   ├── recall_test.py              # exports the reference of project A and scores a search project against it (D1)
│   └── migration/                  # utilities of the legacy cutover of projects A and B
│       ├── build_legacy_graph.py   # writes a migrated project's records into the revised legacy page, with round-trip report
│       ├── check_legacy_graph.py   # checks a page in Chromium: page errors, compact view, stages, screenshots (Slurm)
│       ├── export_legacy_layout.py # writes the layout input of a legacy page, measured in Chromium (Slurm)
│       ├── migrate_legacy_project.py  # migrates a legacy project into a new, validated project folder with its report
│       ├── rekey_project.py        # one-time copy of a migrated project with final keys and PDF names from its records (D6)
│       └── revise_legacy_graph.py  # revises a legacy literature-network page into a new file (run inside Slurm)
├── tests/                          # unit tests and the D7 layout fixtures of both literature projects
├── pyproject.toml                  # dependencies, the command entry point and tool configuration
└── uv.lock                         # locked dependency versions
```
