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

**Status:** setup. The pipeline commands are not implemented yet. Implemented so far: the deterministic map layout (`src/layout/`) and the revision of a legacy literature-network page (`src/outputs/`, run by `scripts/revise_legacy_graph.py`), which embeds that layout and rebuilds the architecture tab's stages and lane diagram from a project's data document. Two browser steps belong to it: `scripts/export_legacy_layout.py` measures a legacy page in Chromium and writes the layout input, and `scripts/check_legacy_graph.py` checks a revised page at three widths in light and dark mode and saves screenshots. The data model of a literature project (`src/project/`), the quote verification against PDF text (`src/evidence/`) and the migration of a legacy project into that model with a contradiction report (`src/migration/`, run by `scripts/migrate_legacy_project.py --config <yaml> --out <new folder>`) are built as well. The quote back-fill of legacy statements (`src/review/`, run by `scripts/run_review.py run|apply`) lets a worker and a checker (by default of another model family) record the quotes, an arbiter settle their disagreements, and checks the result against the PDF before it writes their locators. The judgement extraction of new works goes through the same review pass: an agent records implementations, result, limit, scope, conserved-quantity codes and typed relations, and code checks every item against the vocabulary and the PDF before it is written; the same pass classifies each work without a current checked classification (`--reclassify` every selected one): worker, checker and arbiter of two different models decide its whole bundle (tier, cluster, further clusters, method tags, area, contribution type, method, the method's own name with a quote the code verifies, core) against the project's area and method lists, which `scripts/install_vocabulary.py --project <folder> --vocabulary <approved file>` installs (an entry it no longer names stays valid as retired); a new list entry needs the worker's mark and the checker's explicit agreement, and the outputs label every work whose classification is not checked. What the agent steps share (folder containment, PDF page texts, the page file and the quote locator) lives in `src/extraction/`. The identification of works (`src/sources/`, run by `scripts/identify_works.py`) looks works up in OpenAlex and Crossref, replaces the bibliographic fields with the cleaned, non-blank source values on a work's first identification, only with identity evidence (a filed PDF with text decides; a filed PDF without usable text leaves a work unresolved on its first identification until OCR supplies its text; without either, the record's DOI or an agreeing title search), and reports later differences without applying them, adds the citation edges between works of the project and checks that each PDF belongs to its work. `scripts/recover_texts.py` recovers by OCR (RapidOCR), in a Slurm job, the text of PDFs without a usable text layer (none, as in a scan, or a garbled one). The review runner (`src/review/`, run by `scripts/run_review.py`) checks the statements of works and, as a pass of its own (`--items metadata`), each work's title-page bibliography against its PDF, and applies the results; a third pass (`--items screening`) checks the search's candidates against the inclusion criteria on their abstracts and applies its decisions to `candidates/`. The search (`src/sources/`, run by `scripts/search_works.py`) goes in rounds with screening in between: a query run from an accepted plan records the query hits and seeds, each run's hits are screened on their own (`run_review.py run --items screening --search-run <search run>`, the candidates that most includes cite first), and after each applied screening a snowball round (`--after-screening <screening run>`) follows the search run that screening covered and expands only the screened includes over their references and citations, at most `search.depth` rounds; `scripts/recall_test.py` scores such a chain against reference project A (D1). A one-time re-key (`scripts/rekey_project.py --project <folder> --out <new folder> --cache <page-text folder>`) then copies a migrated project into a new folder in which every work whose bibliography is checked gets its final key and PDF name by D6; every other work keeps its key and PDF name, with the reason in `reports/rekey.md`. Two generators render a migrated project: `scripts/build_xlsx.py` writes the workbook, and `scripts/build_legacy_graph.py` writes the records into the revised legacy page and, on a migration snapshot (no review check or change yet), explains every difference to the page's own data by a named rule; both mark unverified statements and the title of every work whose bibliography is not checked, and list those works, and every work whose classification is not checked, with the reason; a title whose bibliography the agents verified on the title-page images, where the code could not decide, carries its own mark (verified by agent), apart from one evidenced by code. The order for a migrated project is: identification → text recovery in Slurm where needed → identification again and handling of the identity proposals → title-page check `run` and `apply` → re-key into a new folder → statement review there. New PDFs, from the inbox or fetched, enter a re-keyed project through `scripts/import_pdfs.py --project <folder> --cache <cache folder> [<PDF or folder> ...]` on the login node: a PDF of a work without PDF is attached to it, every other one is staged outside the project, identified by its own DOI or by the DOI of a checked identity proposal, title-page checked and only then filed under its final key and PDF name next to the existing reservations, with its original path in `reports/pdf_sources.tsv`; a candidate that does not get there stays pending in the intake with its reason in `reports/import.md`, and a later import without a PDF argument retries it, as does one that gives its PDF; an import that gives only other PDFs makes no identification request and no agent call for it, but still attaches a retained identified PDF to its work without PDF (or reports the holder's conflict) and still publishes a ready one; one without a usable text layer (`OCR pending`) is retried after the text recovery in a Slurm job step that the report names. A PDF whose attachment to its work fails is kept in the intake as well, and a later import attaches it without agent calls. The goal, the binding requirements, the agreed concept and the phases are in [docs/PLAN.md](docs/PLAN.md).

## ⚙️ Setup

The project runs on the OST ICE cluster with sibling folders outside the checkout: `../storage` for durable files (PDFs, handed-over packages, built outputs) and `../runtime` for the Python environment, caches, logs and API keys.

The Python 3.12 environment `../runtime/venvs/native` is built from `pyproject.toml` and `uv.lock` with the command below. It requires the sibling folder `../runtime` to exist already and uv 0.11.7, either as `../runtime/bin/uv` or as the ICE installation `/zfspool/software/uv/uv`, which the script copies there on first use. It runs only inside a Slurm job on a compute node, from a batch script or as an srun step (2 CPUs and 4 GB suffice); the script refuses to run outside a Slurm job and in an `salloc` shell on the login node.

```bash
scripts/provision_native.sh
```

After a change of the dependencies in `pyproject.toml`, add `--lock` to re-resolve `uv.lock` first.

The browser steps use playwright 1.49.1 (development dependency) with its Chromium build. Install it once inside a Slurm job with `PLAYWRIGHT_BROWSERS_PATH` pointing to `../runtime/playwright` (as an absolute path) and `../runtime/venvs/native/bin/python -m playwright install chromium`, and set the same variable in every job that runs a browser step or the browser tests. Without the variable, playwright uses its default browser folder.

## 📂 Repository Structure

```text
.
├── .github/workflows/quality.yml   # CI: refuses PDF, xlsx, pptx, env and secrets paths in the history; lint, format, type checks, tests
├── docs/PLAN.md                    # goal, binding requirements, agreed concept, phases, open points
├── scripts/
│   ├── build_legacy_graph.py       # writes a migrated project's records into the revised legacy page, with round-trip report
│   ├── build_xlsx.py               # writes the xlsx workbook of a project
│   ├── check_legacy_graph.py       # checks a page in Chromium: page errors, compact view, stages, screenshots (Slurm)
│   ├── export_legacy_layout.py     # writes the layout input of a legacy page, measured in Chromium (Slurm)
│   ├── identify_works.py           # identifies works in OpenAlex and Crossref (network; login node on ICE)
│   ├── import_pdfs.py              # attaches new PDFs to their work or stages, checks and files them as new works (login node on ICE)
│   ├── install_vocabulary.py       # installs an approved area and method vocabulary into a project, under the project lock
│   ├── migrate_legacy_project.py   # migrates a legacy project into a new, validated project folder with its report
│   ├── provision_native.sh         # builds the locked environment inside Slurm
│   ├── recover_texts.py            # recovers by OCR the page texts of PDFs without a usable text layer (Slurm job step)
│   ├── rekey_project.py            # one-time copy of a migrated project with final keys and PDF names for checked works (D6)
│   ├── revise_legacy_graph.py      # revises a legacy literature-network page into a new file (run inside Slurm)
│   └── run_review.py               # runs, applies and recovers a review pass of statements, title pages or candidate abstracts (login node on ICE)
├── src/                            # importable package (further pipeline code follows)
│   ├── common/                     # shared file infrastructure: atomic publication of new text and bytes files
│   ├── evidence/                   # quote verification against the text layer of a PDF (PLAN 4.5)
│   ├── extraction/                 # inputs the agent steps share: page file, PDF page texts, quote locator (PLAN 4.3)
│   ├── layout/                     # deterministic map layout of a literature graph (PLAN 4.7)
│   ├── migration/                  # legacy readers and migration into the data model with contradiction report (PLAN 4.8)
│   ├── outputs/                    # legacy-page revision and bridge, xlsx workbook, browser steps (PLAN 4.6, 4.11)
│   ├── project/                    # data model, work keys, checks, store and re-key of a literature project (PLAN 4.2, 4.4)
│   ├── review/                     # review by worker, checker and arbiter against the PDFs: stages, gate, apply, runner (PLAN 4.3)
│   └── sources/                    # OpenAlex and Crossref lookups, identification of works (PLAN 4.3)
├── tests/                          # unit tests and the D7 layout fixtures of both literature projects
├── pyproject.toml                  # dependencies and tool configuration
└── uv.lock                         # locked dependency versions
```
