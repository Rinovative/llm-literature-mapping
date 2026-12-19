---
name: literature-mapping
description: Work with the user in a chat on a literature project with the `llm-literature-mapping` toolbox - create the project, import PDFs, search OpenAlex, fetch open-access PDFs, file findings (works, classification, statements with quotes, slide texts) through `store`, see what is open with `status` and build the outputs (network page, workbook, deck) with `build`. Use when the user asks to start, continue or deliver a literature project with this tool.
---

# Working on a literature project

`llm-literature-mapping` is a toolbox, not a pipeline: it does the mechanical work and files what you find in one standard structure, so that every project gets the same graph, workbook and slides. You do the judgment work with the user in the chat. Read `AGENTS.md` first, and on ICE `ice/AGENTS.md`, which says where each command runs.

## How to work
- The user decides order and scope; no command enforces an order. One flow from earlier chats: `init`, a first network of works from the user's PDFs or your own knowledge, the mechanical search finds more, you refine and classify, `status` shows what is open, `build` writes the outputs.
- At every open choice (tiers, building blocks, search scope, outputs) give a clear recommendation, name the other options in a few words, and let the user confirm with one word.
- Tell the user each time which tool step you use and why, and how you split the work across agents (one per work, one for all, groups by topic or otherwise: the main agent decides). Mention quota once at the start when the work is substantial, never per step.
- You are trusted: judge each work in one pass. No second reading or checking by further agents unless the user asks. The code checks only what it can cheaply and unambiguously (a quote stands in the PDF text; a PDF's title stands on its first pages: `import` and `fetch` leave a PDF with another title unfiled, `store` files it and prints a warning line, so look at that work again) and the outputs mark what it cannot confirm «ungeprüft»; start no further agent for that. The outputs are a first overview, not a citation basis.
- Never edit a project's records, candidates, PDFs, reports or outputs by hand: file findings only through `store`. A command that refuses names the reason; fix the input and repeat. Read `reports/` only when you need the details.

## Starting a project
- A project starts from an idea, an earlier conversation, a list of works or the user's PDFs, or any mix. From an idea, talk the topic through with the user in rounds, as in a chat; from a conversation the user gives you (a log or an export), read it and continue where it ends.
- Run `init` once topic, title and language are clear, and keep the conversation in the project folder under `discussion/` (the log the user gave, or a short record of the rounds); no command reads it. Ask for the PDFs the user already has in `inbox/` and `import` them. When the user wants only their own works classified, set `search_allowed: false` right after `init` and do not search.
- Otherwise search while you talk (OpenAlex through `search --query` first, your own knowledge and the web where they clearly find more) and file each work you settle on with `store` at once, as a new work by DOI, OpenAlex id or arXiv id; a work you found yourself enters the data only when OpenAlex or Crossref resolve it. The user's own works (a list, PDFs) are filed also when no provider knows them (title, year, authors). `fetch` then gets the open-access PDFs and lists the others for the user to download into `inbox/`; a work without PDF still appears in the outputs.
- When the scope is clear, propose in one message the guiding questions (`taxonomy/guiding_questions.yaml`), the topic clusters, the inclusion criteria (`inclusion_criteria` in `project.yaml`; read them again whenever you screen candidates) and the building blocks and presentation choices (`init` below); the user confirms once, then continues as they like: search and snowball, classify, `build`.

## Commands (`llm-literature-mapping <command> --help`; `P` the project folder, `C` an existing cache folder outside every project)
- `init --project P --title T --language de|en`: a new project folder from the one template. When a project starts, offer the building blocks with a recommendation for this topic: literature tiers (how many, which; none is allowed; the page's radial view and the deck follow them), keyword groups, areas, methods with families, the contribution type, the matrix and topic clusters. Offer the `presentation` choices of `project.yaml` the same way: `group_by` (what the deck's overview tables group by: `cluster`, `tier`, `method`, `area`, `contribution`), `slide_columns` and `xlsx_columns` (the overview columns of deck and workbook from `citation`, `method`, `mechanism`, `tier`, `area`, `contribution`, `year`, `cluster`) and `graph_colours` (the page starts coloured by `year` or `tier`); the defaults are cluster, citation-method-mechanism-tier, citation-year-tier-cluster-method-area-contribution and year. Tell the user too that all outputs are built dark (page, workbook and deck) and ask whether any should be light; name those in `light_outputs` (`html`, `xlsx`, `pptx`). A slide template is a pptx the user provides: copy it into the project folder and name its path relative to that folder in `slide_templates` under the theme it serves (`dark: templates/<file>.pptx`); without one the deck uses its built-in design. Then fill `taxonomy/*.yaml` and `project.yaml` with what the user confirmed, and change these choices later on the user's word (the next `build` follows); `scripts/install_vocabulary.py --project P --vocabulary FILE` installs an approved area and method list, which `store` needs before it accepts a new area or method.
- `status --project P`: read only. An invalid project is reported with every error (exit 1); otherwise it prints the works with and without PDF, the number of excluded works, the evidence items by status, the counts of works whose bibliography was not found, of classifications the project would refuse and of core works without slide texts, each of these three with one line per work key, and the number of candidates and of PDFs waiting in `inbox/` and `fetched/` (counts only). Use it to see what is still open.
- `import --project P --cache C [PATH ...]`: PDFs of the inbox, `fetched/` or the given paths are attached to the work their own DOI identifies or filed as a new work; the rest stays with its reason in `reports/import.md`. File such a PDF with `store`: as a new work (`new` and `pdf`), or, for an already catalogued work without PDF, with `key` and `pdf`.
- `search --project P --cache C --run ID (--query TEXT [--query TEXT ...] | --snowball [ID ...])`: OpenAlex query pages, or references and citations of works; hits go to `candidates/` as they are read, the report `reports/search-ID.md` is written when the run ends (a failed run leaves its earlier hits in `candidates/` and writes no new report; repeat the run id to continue). You decide which candidates matter; the PDFs you obtain go to `import` as paths or into `inbox/`.
- `fetch --project P [ID ...]`: open-access PDFs of named candidates or work keys, or, without names, of every work without PDF that has an OpenAlex id or a DOI (name any other work by its key), into `fetched/`; `reports/fetch.md` lists those the user downloads into `inbox/`.
- `store --project P --cache C FILE ...`: your findings (below).
- `build --project P --cache C [--date YYYY-MM-DD]`: the outputs the project lists, as new files `outputs/<name>_<YYYY-MM-DD_HHMM>.html|xlsx|pptx`; it never replaces a file. It also writes the check report `reports/build-<YYYY-MM-DD_HHMM>.md` (counts, works with unverified or missing items, 10 drawn statements with quotes and pages to check against the PDF, works new or changed since the previous report); give the user its path and offer the spot check. The tool keeps no snapshot of the project data: a section you replace is gone. It prints counts of marked items, works not found, core works without slide texts, refused figures and cut texts; tell the user the paths and these counts. An item that needs a quote is marked «ungeprüft» when its quote is not found in the PDF text (a match with line-end hyphenation undone counts as found) and «fehlt» when it has no quote. The outputs leave out the works the project excludes. The deck links each work's PDF as `../pdfs/<file>`, so those links open only while the deck stays in the project's `outputs/`.
- `recover-texts --cache C/pages PDF ...`: text of a PDF without a text layer (`no_text`) by repair or OCR; on ICE only in a Slurm job step through `ice/recover_texts.py`. Then import or store again.
- On ICE `init`, `status`, `import`, `search`, `fetch`, `store` and `build` run on the login node only (the writers hold the project lock); run the scripts in `scripts/` with the interpreter `ice/AGENTS.md` names, not `uv run`.

## Filing findings with `store`
One or more YAML files; the whole call is validated first, a refusal lists every reason and writes nothing. A given section replaces the stored one, sections not given stay. You give a quote and, if you know it, a page (a hint); the code finds the quote in the PDF text and sets page and status, so never give a status.

```yaml
works:
  - key: 2021_Smith_Granular_flow      # a stored work; `pdf: smith.pdf` (relative to this file) would attach a PDF to it while it has none
    classification: {contribution: procedure, area: "Granular media", method: "Graph network", tier: K1, cluster: c2, core: true}
    display: {keywords: [granular flow], description: "One sentence."}
    claims:
      result: {text: "Learns the flow.", quote: "verbatim passage of 20 or more letters from the PDF", page: 4}
      limit: {text: "Fails near walls.", quote: "verbatim passage from the PDF"}
    relations: [{role: extends, target: 2019_Lee_Graph_networks, detail: "Same network, new loss.", quote: "verbatim passage", page: 2}]
    slide:                             # detail slide; `slide: null` removes it; a work gets one only when a statement has text
      problem: {text: "What the work solves.", quote: "verbatim passage", page: 2}
      core: {text: "The method in one statement."}
      results: {text: "The main result.", quote: "verbatim passage", page: 4}
      scope: {text: "Where it applies."}
      footnote: "One line below the fields."
      figures: [[{page: 5, caption: "Figure 3: first words of the caption"}], [{page: 7, caption: "Figure 5: ..."}, {page: 7, caption: "Figure 6: ..."}]]  # up to 3 groups of 1 or 2
  - new: {doi: "10.1000/x"}            # a new work: {doi} | {openalex: W123} | {arxiv: "2101.00001"} | {title, year, authors}
    pdf: lee.pdf                       # its PDF, relative to this file (checked for its title on the first pages: a warning, no refusal)
    classification: {contribution: dataset, area: "Granular media", core: false}
exclude: [W123456]                     # candidate ids or work keys to rule out; an excluded work key leaves all outputs and the counts
```

- Standard per work: `classification` (contribution type, `core` and, where the project lists areas, the area; tier, cluster and method tags where the project has them; `core` follows the tier) and `claims` with quotes. `method` is the procedure the work rests on (a dataset or software gets the procedure it rests on, otherwise leave it out): `store` does not require it. `implementations`, `matrix` and `links` are optional and fit the projects that use them; area and method must be entries of the project's lists.
- A work no provider resolves needs `title`, `year` and at least one author; it is reported as unidentified.
