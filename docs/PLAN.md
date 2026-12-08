# Plan

Project plan for llm-literature-mapping, written from Rino's project brief of 2026-12-08. Section 3 is decided and binding. Sections 4 and 7 are proposals and open questions for the inventory and design review (step 5); this file is updated with its results. Current progress and open items are kept in the local project views (`.project/`), not here.

## 1. Goal

An AI agent (Claude Code or Codex) searches literature for a research question, obtains the PDFs, records each work in a structured form with locators, and builds three outputs from a single dataset:

| Output | Form | Purpose |
| --- | --- | --- |
| Literature network (Literaturnetz) | Standalone interactive HTML with the embedded dataset | Navigate the methodological structure of a field |
| Literature inventory (Literaturinventur) | xlsx | Tabular review, filtering and comparison |
| Literature overview (Literaturübersicht) | pptx, one slide per work | Presentation and quick reading |

The dataset is the single source of truth; the three outputs are views of it and are never edited by hand.

Unlike citation graphs such as Connected Papers, the tool records the methodological chain

> guiding question → method group → building block → implementation → work

and every link in it carries a locator: page, place and a short supporting quote.

### Glossary

| Term in outputs (German) | Term in code | Meaning |
| --- | --- | --- |
| Literaturprojekt | literature project | One research question with its criteria, taxonomy, works and outputs (for example the master thesis or the asphalt edge detection) |
| Themencluster | topic cluster | Top-level grouping of the taxonomy |
| Leitfrage | guiding question | Question the literature project answers |
| Methodengruppe | method group | Family of methods serving a guiding question |
| Baustein | building block | Reusable method component inside a method group |
| Umsetzung | implementation | How one work realises one building block: how, transferability, locator |
| Arbeit | work | One publication with its metadata and PDF |
| Fundstelle | locator | Page, place (section, figure, table, equation) and short quote |
| Ressource | resource | Non-publication item of the legacy data; meaning to be confirmed in step 5 |

## 2. Starting point

- Two literature packages exist: the master thesis (Multiphysics Surrogates for Granular Systems, German) and the asphalt edge detection (English). Each consists of a graph HTML with an embedded dataset, a pptx, partly an Excel file, and a PDF folder. Graph, Excel and pptx were maintained separately, and the build scripts are lost.
- Findings on the master thesis package from the brief, to be re-verified in step 5:
  - Size: 246 works, 326 implementations, 159 building blocks, 58 method groups, 19 guiding questions, 38 resources and 781 literature edges, of which 702 are plain citations, 36 `compares`, 23 `uses` and 20 `extends`.
  - pptx and HTML use different codes for the conserved quantities (Erhaltungsgrössen), partly with different values.
  - 38 % of the 1593 visible graph edges cross cluster boundaries; inside clusters, nodes are not placed near their neighbours.
  - PDF paths reach 248 characters and contain characters such as –, ’, & and (.
- Rino is revising the graph presentation; the revised version becomes the baseline.

## 3. Decided requirements

These are binding. Tests and checks that enforce a requirement name its ID.

- **D1 Agent-operated pipeline.** The AI operates the whole pipeline. Other tools are used only where they are clearly better; for example, search runs through OpenAlex and Semantic Scholar instead of general web search.
- **D2 Automated review carries the quality.** Rino only skims the final product, so automated checks carry the review:
  - every statement has page, place and a short supporting quote, and the quote is verified against the PDF text;
  - anything unverified is visibly marked in every output;
  - every build writes a short check report: new and changed works, inclusion decisions, new and merged building blocks, failed checks, and a sample of 10 statements with their quotes.
- **D3 Inclusion.** The AI decides inclusion by criteria fixed per literature project. Rino can exclude works afterwards through an exclusion list.
- **D4 Taxonomy growth.** The AI may create building blocks and method groups after matching against duplicates. A consolidation run merges duplicates and redirects old IDs. New guiding questions and topic clusters are only proposed, never created.
- **D5 Search on request only.** No scheduled searches for new works.
- **D6 Keys and file names.**
  - One short ASCII key `Year_FirstAuthor[_SecondAuthor|_etal]_ShortTitle`, at most about 60 characters including `.pdf`, names the PDF, the record and the BibTeX entry.
  - A key never changes once assigned; earlier IDs are kept as `legacy_id`.
  - PDFs lie flat in one folder per literature project; categories are data, not folders.
  - A share package has at most one level of short category folders and at most 100 characters per path inside the package; a check enforces this.
- **D7 Uniform graph layout.** The layout is the same for every literature project and needs no manual work. Both existing literature projects are fixed test cases.
- **D8 Never in Git, never behind a login.** PDFs, API keys and built outputs are never versioned. Only open-access PDFs are downloaded automatically; the pipeline never logs in at publishers and lists the remaining PDFs for Rino to download.

## 4. Proposed concept

From the pre-planning; step 5 checks and improves it.

### 4.1 Build or buy

No known product covers the data model and the three outputs. Checked in the pre-planning: Connected Papers, Litmaps, ResearchRabbit, Elicit, ORKG, Undermind, Asta and PaperQA2. Proposal: a lean custom build on existing components. Step 5 repeats this check with own research.

### 4.2 Pipeline

A CLI whose steps are each repeatable and incremental:

| Step | Purpose |
| --- | --- |
| `search` | Query OpenAlex and Semantic Scholar; snowball over references and citations |
| `screen` | Match candidates against the literature project's criteria (D3) |
| `fetch` | Download open-access PDFs through OpenAlex/Unpaywall and arXiv; otherwise list DOI links for a manual inbox (D8) |
| `parse` | Extract PDF text with page numbers; take reference lists from OpenAlex rather than local parsing; heavy tools such as Docling or GROBID only as options |
| `extract` | The agent fills the schema for each work |
| `verify` | Check quotes against the PDF text, IDs, vocabulary and numbers (D2) |
| `build` | Generate xlsx, HTML and pptx plus the check report |
| `check` | Integrity and the path budget of share packages (D6) |

### 4.3 Data model

- Per literature project: one YAML file per work, named by its key; taxonomy files (topic clusters, guiding questions, method groups, building blocks, vocabulary); resources; inclusion criteria; exclusion list.
- Per work: metadata; PDF with sha256; literature tier; cluster; keywords; code and weights; conserved quantities with evidence code; slide texts (problem, methodological core, results, scope, conclusion, figure with page and crop); implementations (building block, how, transferability, locator with page and quote); typed relations (`extends`, `uses`, `compares`, adopts building block). Citation edges are generated automatically.
- Project-specific fields go into an extension block.
- Validation with pydantic.

### 4.4 Generators

- **xlsx** with openpyxl: overview, table of implementations, views grouped by the method tree, approach comparison, research questions and original physics.
- **HTML** as one standalone file with the embedded dataset and a precomputed layout. The existing engine serves as a bridge; whether a rebuild follows (for example Cytoscape.js with fCoSE and d3 for edge bundling) is decided against the revised presentation.
- **pptx** with python-pptx and a template: one slide per work, figures cropped from the PDFs. Slide numbers flow into the graph.

### 4.5 Layout as a deterministic build step

- Arrange clusters by their coupling.
- Inside a cluster, a compound or stress layout: guiding questions, method groups and building blocks inside, works outside.
- Bundle edges between clusters; show them as bands in the overview.
- Labels depend on the zoom level.
- Quality metrics as tests (overlaps, edge length, crossings) and screenshot comparisons, on both literature projects (D7).

## 5. Phases

| Phase | Content | Done when |
| --- | --- | --- |
| P0 | Setup: repository, layout outside Git, environment, CI, this plan; material handover (step 4); inventory, research and design review with Rino, plan update (step 5) | Rino accepts the updated plan |
| P1 | Migrate both literature packages into the data model; for the master thesis the revised version takes precedence; report every contradiction between the sources | Both projects validate; contradiction report reviewed |
| P2 | Generators for xlsx and graph, with a round-trip test against today's files | Round-trip differences are explained |
| P3 | Layout and presentation according to the revised specification | Layout quality metrics pass on both projects |
| P4 | pptx generator | Slides for both projects build from the dataset |
| P5 | Search, fetch and extraction for new works | A search on request adds verified works end to end |
| P6 | Optional: export to BibTeX or Zotero | — |

## 6. Infrastructure

The project runs on the OST ICE cluster in the standard layout `~/work/llm-literature-mapping/`:

| Path | Content | In Git |
| --- | --- | --- |
| `repo/` | This repository: code, tests, docs, maintained configuration | yes |
| `storage/` | Durable files: handed-over legacy packages (read-only), PDFs per literature project, inbox for manually downloaded PDFs, built outputs and check reports | no |
| `runtime/` | Python environment `venvs/native`, uv and its cache, logs, scratch, API response and parsed-text caches, `secrets/` for API keys | no |

Subfolders of `storage/` are created when first needed; step 4 names the handover folder.

### Environment and checks

- Python 3.12 in `../runtime/venvs/native`, built from `pyproject.toml` and `uv.lock` only inside Slurm with `scripts/provision_native.sh` (`--lock` after a dependency change).
- CI (`.github/workflows/quality.yml`) refuses PDF, xlsx, pptx, env and `secrets/` paths anywhere in the Git history (D8) and runs Ruff, mypy, basedpyright and compileall; pytest joins with the first tests.

### Literature APIs

Probed from the ICE login node on 2026-12-08:

| Service | Result | Consequence |
| --- | --- | --- |
| OpenAlex | reachable | Without a key, all users behind the same IP share a free budget of 0.10 USD per day; one search cost 0.001 USD. A free personal key gives 1 USD per day and is required |
| Semantic Scholar | reachable; first search answered 429 | Unauthenticated requests share one rate-limited pool; a free key is recommended |
| Unpaywall | reachable | Every request requires a contact e-mail parameter |
| arXiv API and PDFs | reachable | No key needed |
| doi.org, Crossref | reachable | No key needed |

API keys live in `../runtime/secrets/` (mode 700), are never versioned and never printed. A Slurm job on a compute node downloaded packages from PyPI on 2026-12-08; whether the scholarly APIs are reachable from compute nodes is not yet tested.

## 7. Open questions for step 5

- Where the per-project dataset lives: versioned in this repository, in a separate data repository, or only in `storage/`.
- Meaning of legacy fields: literature tier, code and weights, evidence code, resources.
- Graph engine: keep the existing engine as a bridge or rebuild after the revised specification.
- PDF text extraction library (licence: PyMuPDF is AGPL; alternatives such as pypdfium2 or pdfminer.six) and the tolerance of quote matching (ligatures, hyphenation, scanned PDFs).
- Which pipeline steps run on the login node and which in Slurm.
- Output language per literature project.
- Unpaywall contact address and the API keys (Rino).

## 8. Working agreement

- Each step is agreed with Rino. Tasks, decisions and results are recorded in the local project views (`.project/`).
- Anything that overwrites or deletes, needs a force push or substantial compute time is asked first; Slurm use follows the ICE rules.
