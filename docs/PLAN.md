# Plan

Project plan for llm-literature-mapping, written from Rino's project brief of 2026-12-08 and updated with the results of the inventory and design review of 2026-12-11 (step 5). Section 3 holds Rino's binding requirements; section 4 is the agreed concept; section 7 lists what is still open. Current progress and open items are kept in the local project views (`.project/`), not here.

## 1. Goal

An AI agent (Claude Code) searches literature for a research question or starts from PDFs the user already has, records each work in a structured form with locators, and builds up to three outputs from a single dataset:

| Output | Form | Purpose |
| --- | --- | --- |
| Literature network (Literaturnetz) | Standalone interactive HTML with the embedded dataset | Navigate the methodological structure of a field |
| Literature inventory (Literaturinventur) | xlsx | Tabular review, filtering and comparison |
| Literature overview (Literaturübersicht) | pptx, one slide per work | Presentation and quick reading |

The dataset is the single source of truth; the outputs are views of it and are never edited by hand.

Unlike citation graphs such as Connected Papers, the tool records the methodological chain

> guiding question → method group → building block → implementation → work

and every link in it carries a locator: page, place and a short supporting quote.

The tool is meant for colleagues as well: it is published under the MIT licence, works with any literature project and is driven by Claude Code through simple commands (D9–D11).

### Glossary

| Term in outputs (German) | Term in code | Meaning |
| --- | --- | --- |
| Literaturprojekt | literature project | One research question with its criteria, taxonomy, works and outputs, kept in its own folder (for example reference project A (German, 316 works) or reference project B (English, 105 works)) |
| Themencluster | topic cluster | Top-level grouping of the taxonomy |
| Leitfrage | guiding question | Question the literature project answers |
| Methodengruppe | method group | Family of methods serving a guiding question |
| Baustein | building block | Reusable method component inside a method group |
| Umsetzung | implementation | How one work realises one building block: how, transferability, locator |
| Arbeit | work | One publication with its metadata and PDF |
| Fundstelle | locator | Page, place (section, figure, table, equation), short quote and verification status |
| Ressource | resource | Non-publication item: dataset, software, benchmark or industrial product, linked to works |
| Architektur | architecture | Optional project extension: a target architecture with modules, groups, development stages and data flows |

## 2. Starting point

Inventory of 2026-12-11 (verified against the files in `storage/inputs/`):

| | Reference project A (German, 316 works) | Reference project B (English, 105 works) |
| --- | --- | --- |
| Works | 316 (core tiers K1 44, K2 83, G 52; comparison V 127; data R 10) | 105 (23 marked core) |
| Implementations · building blocks | 396 · 181 | 240 · 160 |
| Method groups · guiding questions | 58 · 19 | 48 · 16 |
| Resources | 41 | 27 |
| Literature edges | 930 (841 cites, 39 compares, 30 uses, 20 extends) | 365 (181 · 111 · 49 · 24) |
| PDFs · pages | 310 · 9,068 (median 20 pages) | 122 · 1,586 (median 11) |

- The brief's figures (246 works, 781 literature edges) describe an older state; 70 works were added since.
- HTML, xlsx and pptx of reference project A contain the same 316 works with the same years and DOIs and the same titles apart from one difference in capitalisation; the xlsx adds 48 implementation texts, 18 building-block assignments and 129 physics classifications.
- No statement in either package carries a verbatim quote; under D2 the whole legacy content is unverified.
- Building-block IDs (`A…`) are generated at load time from the sort order of names; renaming a block shifts meanings, so migration freezes today's assignment.
- Conserved quantities: the deck's publication entries and the HTML differ in 401 cells across 138 works. A paper check of 20 of them (2026-12-11) found the deck right in 7, the HTML in 5, both defensible in 3, neither in 4, unclear in 1. Most differences are two coding systems rather than contradictions; the deck's system is finer (section 4.4).
- PDF paths reach 194 (project A) and 197 (project B) characters; 10 project A works have no PDF, 4 project A PDFs belong to no work.
- Both HTML files run the same engine; project A's file has the newer version. At every load it routes 1,863 edges around obstacles in the browser, which takes about 17 s.
- Project A's graph is revised before P1 (section 4.11); the revised file replaces the original at its place and becomes the baseline. The layout component built for it is the first piece of this repository (section 4.7).

## 3. Decided requirements

These are binding. Tests and checks that enforce a requirement name its ID.

- **D1 Agent-operated pipeline.** The AI operates the whole pipeline. Other tools are used only where they are clearly better; for example, search runs through OpenAlex instead of general web search. Semantic Scholar is added only if a recall test shows that OpenAlex search plus snowballing misses relevant works. The reference set is reference project A (German, 316 works); the test passes when at least 90 % of the 179 core works (tiers K1, K2, G) are found; comparison literature (V) and data publications (R) are reported, not scored.
- **D2 Automated review carries the quality.** The user only skims the final product, so automated checks carry the review:
  - every statement has page, place and a short supporting quote, and the quote is verified against the PDF text;
  - anything unverified is visibly marked in every output;
  - every build writes a short check report: new and changed works, inclusion decisions, new and merged building blocks, failed checks, and a sample of 10 statements with their quotes.
- **D3 Inclusion.** The AI decides inclusion by criteria fixed per literature project. The user can exclude works afterwards through an exclusion list.
- **D4 Taxonomy growth.** The AI may create building blocks and method groups after matching against duplicates. A consolidation run merges duplicates and redirects old IDs. New guiding questions and topic clusters are only proposed, never created.
- **D5 Search on request only.** No scheduled searches for new works.
- **D6 Keys and file names.**
  - The key names the record and the BibTeX entry: `Year_Author1[_Author2][_etal]_Title_words`. One author stands alone, two authors both, three or more as the first two plus `etal`. The year has four digits; a missing year gives `nd`. The title part keeps the title's wording up to its second significant word; significant are all words except articles and small words such as prepositions and conjunctions. A hyphenated title word counts as one word, its parts joined with `_` (`Physics_informed`, `A_stable`).
  - The PDF name is the key followed by further title words, at most 80 characters including `.pdf`, so it starts with the key. A key has at most 76 characters, so that key plus `.pdf` always fits. A longer candidate is shortened when the key is assigned, step by step until it fits: title words are dropped from the end down to the first significant word; then a second author becomes `etal`; as a last resort the key is cut at 76 characters, even inside a word.
  - ASCII only (ä becomes ae, ø o, æ ae, ł l, ı i and similar letters are transliterated, accents dropped, hyphenated names joined); a surname in Greek is transliterated by ISO 843, one in Cyrillic by ISO 9, for the key only, while the record keeps the printed form; a name with a letter that cannot be transliterated (any other script) is refused, a title word drops it; articles dropped, cuts only at word boundaries, and a cut name never ends on a small word such as "for" or "with"; the last-resort cut of a key above is exempt from both rules.
  - A new key that collides with an existing one gets `a`, then `b`, … directly after the year (`2020a_…`); the existing key stays unchanged. The suffixed key is shortened by the same steps if needed, and the next suffix is tried until the key is unique; after `z` follow `aa`, `ab`, …. When a key is assigned, keys and PDF names are unique also without regard to case, and every key reserves its bare PDF name.
  - The author surnames of a key are the checked family names of the work's title-page bibliography (section 4.3), the first two as above. A surname in a script without transliteration (anything but Latin, Greek or Cyrillic) gives no key: the work keeps the key and PDF name it has, with the status "checked, naming unresolved", kept apart from "bibliography unchecked" (decided by Rino).
  - Neither key nor PDF name changes once assigned; earlier IDs are kept as `legacy_id`. One exception, decided by Rino on 2026-12-14 so that key and data match and later limited to checked data: a migrated project is re-keyed once, after its title-page check (section 4.3) and before its folder goes to `storage/`. The re-key copies the project records and the declared PDFs into a new folder. A work whose four bibliographic checks (title, authors, year, citation label) are current against its PDF gets its key and PDF name by this rule from its checked year, title and byline surnames; every other work keeps its key and PDF name as a reservation that the new names avoid, with its status and reason in `reports/rekey.md`: "bibliography unchecked" (no declared, filed or readable PDF, or missing or stale checks) or "checked, naming unresolved". `reports/rekey.tsv` lists every work's key and PDF name before and after, every work keeps its `legacy_id`, and a folder holding the re-key report is refused, so only the migration snapshot is re-keyed. From then on every key and PDF name of the new folder is final, the retained ones included.
  - PDFs lie flat in one folder per literature project; categories are data, not folders.
  - A share package has at most one level of short category folders and at most 100 characters per path inside the package; a check enforces this.
- **D7 Uniform graph layout.** The layout is the same for every literature project and needs no manual work. Both existing literature projects are fixed test cases.
- **D8 Never in Git, never behind a login.** PDFs, API keys and built outputs are never versioned. Only open-access PDFs are downloaded automatically; the pipeline never logs in at publishers and lists the remaining PDFs for the user to download into the inbox.
- **D9 Tool and literature projects are separate.** The tool is installed once; each literature project is a self-contained folder created by `init` and stored wherever its owner chooses (Rino: `storage/<project>/`). The tool keeps a snapshot of the project data before every run; putting a project folder under Git is optional. The tool is meant for colleagues and is published under the MIT licence with English documentation; Rino makes the repository public himself after Claude has checked its Git history and documentation. Personal paths, addresses and keys stay out of the repository, and each user keeps their own API keys outside it.
- **D10 Own literature first.** After `init` the user is asked to place every PDF they already have into the inbox, as they are: subfolders of any depth and other files are allowed; with none, the user says to continue. Given PDFs are identified, renamed (D6), filed and used as the starting point. Whether the tool searches at all is a setting per literature project; without search it builds the outputs from the given PDFs only.
- **D11 Commands first, agent for judgement.** Every step is a command that also runs without an agent. Claude Code drives the commands through the repository's `CLAUDE.md` and does only the steps that need judgement (screening, extraction, taxonomy matching); everything deterministic runs in code, so no agent quota is spent on it.

## 4. Concept

Agreed with Rino in step 5 (2026-12-11). The data model of section 4.4 is a working basis: Rino reviewed it after the pilot of section 4.8 and decided its extension on 2026-12-14 (section 7).

### 4.1 Build or buy

No product covers the data model and the outputs; Elicit and ORKG come closest, each in part (research 2026-12-11, after the pre-planning check of Connected Papers, Litmaps, ResearchRabbit, Elicit, ORKG, Undermind, Asta and PaperQA2). The tool is a lean custom build on existing components: pyalex for OpenAlex, rapidfuzz for matching, pypdfium2 for PDF text, openpyxl and python-pptx for the office outputs, numpy for the layout. AGPL components such as PyMuPDF are excluded because of the MIT licence.

### 4.2 Tool and project folders

```
<tool checkout>/                 one installation, updated independently of any project
<project folder>/                one literature project, for Rino under storage/<project>/
  project.yaml                   schema version, name, title, language, outputs, search allowed, inclusion
                                 criteria, exclusion list, edge-type weights, tiers, optional matrix columns
  taxonomy/                      the whole taxonomy: guiding questions, topic clusters, method groups,
                                 building blocks, method families, physics codes, keywords
  works/  resources/  architecture.yaml (optional)
  inbox/                         PDFs the user adds (D8, D10)
  pdfs/                          filed PDFs, flat, named by D6; never in Git
  supplements/                   supplementary files of works, under their keys; never in Git
  outputs/  reports/             built outputs and check reports
  snapshots/                     project data before each run (D9)
```

- `init` writes the folder, a `project.yaml` to fill in and a `.gitignore` that excludes PDFs, supplements, outputs and snapshots.
- The output language is fixed per project; the interface texts of the HTML exist in both languages and follow it.
- Heavy steps run through Slurm on ICE and directly elsewhere; the ICE settings are an optional profile, not a separate code path.

### 4.3 Commands and process

| Command | Purpose |
| --- | --- |
| `init` | Create a project folder and ask for existing PDFs (D10) |
| `status` | Show the state of the project and the next step |
| `import` | Read the given PDFs and folders (inbox or fetched) recursively, subfolders included, and every candidate the intake still holds; identify each PDF by its own DOI (the DOI of its title block, looked up in OpenAlex, else Crossref) or, after the title-page check, by the DOI of an accepted identity proposal, never by a title search; attach a PDF to the work it identifies when that work has no PDF, and take every other one through the intake: recover the text of PDFs without a usable text layer (blank or garbled) where needed, check the title-page bibliography, then assign key and name from the checked data next to the existing reservations, file it flat (D6) and create its work record. Its original path goes into `reports/pdf_sources.tsv` and the intake state, not into the record. A PDF that does not get that far stays where it is, pending in the intake with its reason in `reports/import.md`; a later import without a PATH retries it, as does one that gives its PDF, while one that gives only other PDFs does not advance it (no identification request, no agent call) but still attaches a retained identified PDF or reports its conflict and still publishes a ready one (`scripts/import_pdfs.py`, order below). Planned, not built: folder names as hints (for example for the topic cluster), reference lists (BibTeX, RIS, CSV) that help the identification, supplements of a work in `supplements/` under its key, legacy outputs (graph HTML, pptx, xlsx) handed to migration, and the listing of what it cannot assign in the check report |
| `search` | Query OpenAlex and snowball over references and citations, only if the project allows search; imported works can seed the snowball |
| `screen` | Match candidates against the project's criteria on their abstracts (D3; agent) |
| `fetch` | Download open-access PDFs from the OpenAlex locations and arXiv; otherwise list DOI links for the inbox (D8) |
| `parse` | Extract the text with page numbers (pypdfium2); reference lists come from OpenAlex, not from local parsing |
| `extract` | Record each work in the schema (agent) |
| `verify` | Check quotes against the PDF text, IDs, vocabulary and numbers (D2) |
| `build` | Generate the selected outputs plus the check report |
| `check` | Integrity and the path budget of share packages (D6) |

- Identification (Rino 2026-12-14): OpenAlex is the canonical source of title, authors, year, publication date, DOI, OpenAlex ID and open-access state, Crossref where OpenAlex does not know the DOI. On a work's first identification every non-blank source value replaces the record's (a blank or missing one keeps it); titles are cleaned typographically (HTML entities, recognised HTML, JATS and MathML tags, Unicode NFC, whitespace, dash and quote forms), author names by the entity, NFC, whitespace and quote rules; the source is recorded as `identified_from` and the source report lists every change once. The year is the year of the print or issue date Crossref gives for the work's DOI (`published-print`, else the issue's print, else the issue's online date), else the source's year (Rino 2026-12-16: the year of the volume or issue, never an online-first date). Later runs change no bibliographic field and only report differences, except the year of a work whose title page is not attested as the published version, which follows the year of the source it was identified from (with the citation label of an other-version bibliography); citation edges to works identified later are still added. A found work is applied only with identity evidence: a filed PDF whose text was read decides alone (it must name the title and an author surname); a filed PDF without usable text leaves a work unresolved on its first identification until OCR supplies its text; without either (no filed PDF, or a usable text layer without text on its first pages), the record's own DOI counts, or a title search whose applied answer (that of the hit's own DOI, when the hit has one) still matches the record's title (similarity of at least 95) and, when the record has a year, its year (within one), and shares an author surname; without evidence the work stays unresolved. The identified title and year are what the title-page check reviews; the re-key names a work only from the checked data (D6).
- Title-page check (Rino 2026-12-14/15): `scripts/run_review.py run --items metadata` is a review pass of its own (the plan keeps the pass, apply takes it from there). Every work with an identified record, a filed PDF and text on its first two pages that passes the PDF identity check gets one item, decided as one bundle by worker, checker, correction round and arbiter on those two pages: the PDF version (`published`, or `other` for a preprint, report or unclear version), the authors in byline order with family and given names, title and year, and a quote of byline, title and year on one page; any other work stays unresolved with its reason, a work not identified gets its identity proposal. The gate checks each quote on that page alone and that title, byline and year stand in them: the title is similar to the identified title and, for a published version, the page is the first that prints it; the byline is this work's whole author run, starting on the title's last line or right below it, with no reference heading before it and no name line of a left-out person next to it or below its affiliation lines, every person in order (names compared case-aside with accents folded; markers, separators, annotations and affiliation lines between the names admitted only in the closed forms the module `src/review/review_gate.py` documents); the year is a whole four-digit number, for an article in a volume or issue the year of that volume or issue (the version of record, Rino 2026-12-16), never an earlier online-first date. Where the page's text refuses a byline, the gate also reads the page layout of the text layer (positions and fonts of the words, `src/evidence/evidence_layout.py`) and judges the byline again with the same rules on a layout view that drops affiliation lines set smaller or lighter than the names and separates names on one line by a wide gap (module notes of `src/review/review_gate.py`, Layout view). The gate derives the citation label; another version keeps the identified title and year, and its identified authors unless the byline shows other people or another order (the same people are the same family names with accents folded and given names in one of the closed forms of the gate's loose attestation, documented in `src/review/review_gate.py`: a middle name may be missing, initials may stand for words and be added, a whole given name is never added; a byline in another script takes the printed names). Apply writes title, authors, year, citation label and the bibliography with four checks (`confirmed` when unchanged, else `corrected`) and audits each change; a refused, declined or excluded work loses those four checks. The outputs mark the title of every work whose four checks are not current against its PDF (the inventory's overview, the graph's paper title) and list those works with the reason in their build summary.
- Order for a migrated project (the cutover of projects A and B, on a quiescent migration snapshot): identification (`scripts/identify_works.py`, login node) → text recovery of PDFs without a usable text layer (blank or garbled) where needed (`scripts/recover_texts.py`, Slurm job step) → identification again and handling of the identity proposals → title-page check `scripts/run_review.py run --items metadata` and `apply` → the one-time re-key `scripts/rekey_project.py --project P --out O --cache <page-text folder>` into a new folder (D6) → the statement review in that folder.
- Order for new PDFs (`scripts/import_pdfs.py --project P --cache C [PATH ...]`, login node; inbox and fetched PDFs alike): a PDF whose own DOI identifies a work of the project without PDF is attached to it; every other new PDF is staged outside the project in `C/intake/` (a one-work project under a temporary key with a snapshot of the PDF; the original stays in place and is no longer needed), identified by its own DOI, title-page checked (metadata pass and apply on the stage; an unidentified PDF gets an identity unit, whose accepted proposal is identified and checked in a fresh run), and once it is identified, its four checks are current and its key surnames transliterate it gets its final key and PDF name next to the existing reservations and the files in `pdfs/` under the project lock, where every decision is made again against the current records (D6); the names are persisted before the first write, so an interrupted publication resumes with them, and the candidate counts as filed once its work and PDF verify. A PDF whose attachment fails in the publication is retained in the intake too, and a later import attaches it from its snapshot without agent calls while its page texts still match its identification. A candidate that does not get that far stays pending in the intake with its reason, and a later import without PATH retries it, as does one that gives its PDF (as a file or inside a folder): `OCR pending` (no usable text layer: blank or garbled) after `scripts/recover_texts.py --cache C/pages <staged PDF>` in a Slurm job step, both commands listed in `reports/import.md`; a stopped check resumes; an applied check stands until the staged record or its page texts change, which gives a fresh run; a completed check that left the work unidentified (with the identity unit's reason), unresolved, declined or refused, text only on later pages and an unsupported script in a key surname stay pending with their reason. An import that gives only other PDFs does not advance such a candidate: it makes no identification request and no agent call for it, but its publication still attaches a retained identified PDF to its work without PDF (or reports the holder's conflict) and still publishes a ready one.
- Agent steps run through the review runner: `run` has the agents work, per group of works, on the pages selected by code and gates each answer against the schema and the quotes against the PDF as it ingests it; `apply` verifies every group's finished chain before it writes the records.
- `CLAUDE.md` in the tool repository describes the process, so a user can say "clone the tool and start a literature project on X with my PDFs, no search, HTML only" and Claude Code runs `init`, sets the project file, `import`, `extract`, `verify`, `build` and `status`.

### 4.4 Data model

- `project.yaml` as in section 4.2. Edge-type weights cover every edge type, with these defaults editable in the project file: literature extends 3, compares and uses 2, cites 1; method hierarchy (question → group → block) 3, work → building block 2; resources describes 2, refers to 1. The layout uses them as attraction (section 4.7), the display as line strength: in the overview weight 1 is faint and weight 3 strong, and a selected node shows all its edges at full strength. No weight is set per edge by hand.
- Taxonomy files: topic clusters, guiding questions, method groups with subgroups, building blocks with their hierarchy; legacy IDs are frozen as `legacy_id`.
- One `works/<key>.yaml` per work: metadata (title, authors, year, DOI, OpenAlex ID; PDF name and sha256 when a PDF exists; the title-page bibliography the review checked, with structured author names, the PDF version and the locators of title, byline and year), literature tier, cluster, keywords, code and weights links, access notes, implementations (building block, name, how, transferability, physics tags, locator), typed relations (`extends`, `uses`, `compares`, adopts building block; citation edges come from OpenAlex), conserved-quantity statements, and slide texts with a figure crop.
- Slide texts and figure crops are extracted only when the project's outputs include the pptx; adding the pptx later extracts them for the existing works. Narrowing a single `build` call changes only what is generated, not what is extracted.
- Every statement carries a locator `{page, place, quote, status, source}`; `status` is one of `verified`, `verified_normalized`, `needs_review`, `unverified`, `no_text`. A verified statement has page, place and quote; an `unverified` one may lack the quote (legacy data) or the page. A statement keeps this locator as its primary evidence and may hold further quotes in `supporting` (a matrix cell likewise, by column key of a held cell).
- Conserved quantities use the deck's coding system, with its criteria copied verbatim into the schema: R fixed particle identity or constant model mass; P opposite contributions close the balance of an inner pair; D the balance holds for the executed discrete integration step; B the continuous-time model equation contains the balance; M the property is derived mathematically under named assumptions; T the property enters training as a constraint or residual; V a numerical or experimental test shows the stated behaviour; X a counterexample violates the property within the stated system boundary; `?` no reliable evidence; `–` not applicable to the model; codes combine with `+` (`B+M`).
- Each conserved-quantity cell keeps every reading with its raw value and source: the deck reading in the deck's codes, the HTML reading in its own codes (for example `H`, or unrated), so migration loses and rewrites nothing, until the review resolves the readings into the audit; an unrated or empty reading of the graph page alone goes to the migration audit by rule (section 4.8). A verified cell has a PDF locator.
- `resources/`: datasets, software, benchmarks and industrial products with their links to works.
- `architecture.yaml` (optional extension with a fixed schema for every project): modules with name, purpose and linked works, groups, development stages (order, new modules, variants with one reference variant, a line "important when"), data flows and one explanatory figure per stage. The architecture tab is built only for projects that fill it.
- Schema version 2 (`project.yaml` `schema_version: 2`; a version-1 folder is refused and migrated again): relations, application evidence and resource–work links carry stable ids `r<n>`, `e<n>`, `l<n>` (n of at most nine digits), allocated one above the largest taken number and never reused (an id a check or audit path names stays taken); a field path selects a list item by its `legacy_id` (implementations) or `id`, and a malformed path is refused. A work or resource holds `checks`, one per item path, each with the digest of the item's field path, value and evidence together with the PDF, its page texts and the extractor it was checked against (`project.checks.item_digest`: a list of id-bearing items by its ids, a matrix cell with its label, locator and supporting quotes, any other path by its value), and an append-only `audit` of what a correction replaced, removed or resolved (its path and readings need not resolve). The component labels at the ends of a legacy inheritance row are fields of the relation's legacy position, and the origin URL of a resource description or connection is a field `origin_url`. The re-key (D6) admits only the four bibliographic checks of a work: their digest leaves out the PDF source of the bibliography's locators, so the renamed PDF keeps them; it copies them verbatim and verifies them against the bytes and page texts of the copied PDF before it publishes. It refuses any other check, because such a digest binds the old names, and keeps the audit as history: only the implementation selectors of its paths follow the new ids.
- One loader validates everything with pydantic and refuses invalid files.

### 4.5 Quote verification

Three stages: exact match after normalisation (Unicode, ligatures, quotes and apostrophes, whitespace); exact match with line-end hyphenation undone, recorded as `verified_normalized`; fuzzy match from 90 % similarity, recorded as `needs_review` and never as verified. In stage 2, on top of the normalisation of stage 1, a line-end hyphen is undone only before a lowercase letter, and pdfium's hyphen mark (U+FFFE) between a letter and a letter that is not lowercase reads as a hyphen (`Navier`, mark, `Stokes` matches `Navier-Stokes`). Two readings are known to be false and stay visible as a normalized match: a suspended hyphen at a line end before a lowercase word (`Ein-` / `und`) is joined, and a formula glyph that pdfium could not map between two letters reads as a hyphen. Quotes have a minimum length, and numbers and negations must match exactly. A scanned PDF without a text layer gets `no_text` until `scripts/recover_texts.py` (RapidOCR in a Slurm job) replaces its empty text-layer cache entry with the recognised text, which every later check is then bound to through the OCR extractor. The sample of the check report (D2) draws from the verified statements and takes all of them when there are fewer than 10.

### 4.6 Generators

- The project file selects the outputs (default HTML, xlsx, pptx); `build` can narrow the selection further. The check report is always written.
- **HTML**: in P2 the generator writes the dataset into the revised graph of project A (bridge and round-trip test); in P3 a new generator with the layout of section 4.7 replaces it.
- **xlsx** with openpyxl: overview, implementations, views grouped by the method tree, approach comparison, research questions and original physics.
- **pptx** with python-pptx and a template: one slide per work, figures cropped from the PDFs; slide numbers flow into the graph.

### 4.7 Layout as a deterministic build step

- Two stages: cluster centres from the quotient graph of the topic clusters (stress, coupling as weight), regions sized by their content and kept apart; inside each cluster a stress layout with guiding questions, method groups and building blocks inside and works outside, then overlap removal of node and label boxes. Edge-type weights pull strongly related nodes together.
- Edges between two clusters are bundled along the line between the two cluster centres (hierarchical edge bundling after Holten, closed form, no iteration). In prototype round 1 the control points are where that line leaves the source cluster and enters the target cluster (beta 0.85), and the overview shows one band per cluster pair. Edges inside a cluster stay straight; a selected node shows its edges unbundled.
- Positions, paths and cluster captions of the overview map are computed at build time and embedded; the browser does not route them. The compact neighbour view depends on the selected node, so the browser lays it out on click with the same closed-form bundling (a few dozen nodes).
- Same data, same layout (sorted input, fixed seed).
- Quality metrics as tests on both projects (D7): node and label overlaps, labels over other nodes, edge crossings (counted on the straight segments between connected nodes, as in the prototype), edge-length spread, cluster separation (silhouette of the node positions by topic cluster), determinism hash, plus screenshots.
- Acceptance on both projects: no node or label overlaps and no label over another node; crossings and cluster separation at least as good as in the revised graph of project A (P0) and, for project B, as in its prototype run; two runs give the same hash; Rino accepts the screenshots at three window widths.
- Prototype round 1 (2026-12-11, project A): load time 16.7 s → 0.4 s; label overlaps 51 → 0; edge crossings 135,451 → 76,477; cluster separation 0.51 → 0.64. fCoSE was compared and dropped (169 label overlaps, overlapping clusters).

### 4.8 Migration

- Project A: the revised graph HTML is the primary source; xlsx and deck add their extra content with the source recorded; a contradiction report lists every conflict, including works without PDF and PDFs without work.
- Conserved quantities: the deck's publication entry is the starting value, the HTML value is kept as second reading with its source; all stay `unverified` until checked against the PDFs.
- Project B: migrated with the same structure and then aligned to project A; its product catalogue becomes resources.
- The migration files each listed legacy PDF into `pdfs/` of the new project under its PDF name, verified against its recorded sha256.
- Links: a link label such as «PDF öffnen» is presentation, not a reading, so a workbook code, weights or data link is compared by its target only. The datasheet, model, price and reference links of a catalogue row that names a model become links of the resource, exact duplicates dropped. A workbook code, weights or data link fills a link list the graph page left empty, with the empty page reading kept as an alternative; a link with another target than those of a list the page filled is an alternative. The contradiction report shows every value in full.
- Readings no PDF review decides are resolved by fixed rules at the end of the migration (decided on 2026-12-14: no alternative stays open, nothing is checked by hand); each rule writes one audit entry per field (`alternative_resolved`, the value before, the removed readings, `migration rule <name>`), and the report counts them per rule and field. In order: an empty reading (null, empty, or a statement whose text is blank and whose locator names no page or place) is resolved, so a graph page's unrated or empty reading goes to the migration audit before the PDF review, while a blank statement with a page or place stays for the review, which shows its locator; a workbook text that extends an implementation's description or transferability becomes that statement before the review; a link to a target the list lacks is appended as another target of the same work, one to a listed target keeps the listed entry; the publication URL and the tier keep their value when set, else take the first reading; the bibliographic title (set later by the identification) and the deck slide (the table slide) keep their value. Every other alternative stays for the review against the PDF, including the readings of a detail slide whose citation names several works, which each candidate gets with a note naming the slide and all candidates. Further workbook physics labels map to taxonomy codes through `workbook.physics_labels`; a label mapped to no code is dropped with a report line.
- All legacy statements enter as `unverified`. A pilot with 10 project A works tests the data model on real files: an agent adds the quote of every statement, code verifies each quote against the PDF (section 4.5), and the agent quota is measured (`/usage` before and after). Rino then reviews the data model and decides how far to back-fill (core works first, the rest, or all); decided on 2026-12-14: all works (section 7).

### 4.9 Agent quota

Reading and extracting about 250 works needs roughly 8–12 million tokens (median 20 pages of about 3,400 characters, plus output and agent overhead), equal to about 25–40 USD with Sonnet or 50–80 USD with Opus at API prices without caching. Subscription quotas are not published, so the pilot of section 4.8 measures the real cost. Savings come from D11: extracted text instead of page images, pages selected by code, screening on abstracts, quote checks in code. OpenAlex costs stay small (a search run below 1 USD).

### 4.10 Recall test (D1)

- Reference: the 316 works of project A, grouped into core (K1, K2, G: 179), comparison literature (V: 127) and data publications (R: 10).
- Coverage, as a diagnostic only: resolve every reference work in OpenAlex (by DOI, free; otherwise by title) to show what OpenAlex knows at all.
- Search as in operation: queries built from the 19 guiding questions plus at most 3 documented seed works, then snowballing over references and citations for 1 to 2 levels. The reference set never enters the queries and is not imported as seeds.
- Recall is measured per group; the test passes with at least 90 % of the core works. On gaps, a check shows whether Semantic Scholar finds the missed works; only then is it added (D1).
- Cost below 1 USD at OpenAlex; the test runs in Slurm and is the acceptance of P5.

### 4.11 Revision of reference project A's graph (P0)

Rino's decisions of 2026-12-11 on project A's existing graph:

- Order: Claude shows before-and-after images first and implements after Rino's approval. A script in this repository produces the revised file from a working copy under `runtime/tmp/`; the working copy is deleted once Rino accepts the revised file. Writing the file in place needs his approval at that time.
- Map: the layout of section 4.7, embedded at build time. Round 2 adds label backgrounds, less grid-like placement, better use of the window width, precomputed cluster captions, the edge-type weights, and a redesigned compact neighbour view (selection centred, clean topic sectors, bundled edges).
- Architecture tab (the optional extension of section 4.4): the menus open above the building-block toggle; the lower diagram shows the building blocks in framed lanes, with missing blocks faded, new ones highlighted, names instead of internal codes, and labels wrapped and never enlarged beyond their natural size. The upper block diagram gets three fixes: a title no longer covers a symbol, a loop no longer runs around the whole figure, and no block is clipped at 1440 px.
- Development stages: nine stages, stepped through linearly, each answering one question and yielding something testable. The variants of a stage are shown side by side with one marked as reference; a line "important when …" stands below the stage text and appears as a tooltip on the stage button. One drawn SVG figure per stage replaces the text sketches. There is no fixed decision logic by measured result.
- The lane assignment, the stage contents and their questions are project content, recorded in the project's own notes outside this repository.
- Validation: screenshots in Chromium at three widths from ultra-wide to narrow, menu checks, load-time measurement, Codex review.

## 5. Phases

| Phase | Content | Done when |
| --- | --- | --- |
| P0 | Setup: repository, layout outside Git, environment, CI, this plan; material handover (step 4); inventory, research and design review with Rino, plan update (step 5); revision of project A's graph with the layout component (section 4.11) | Rino accepts the updated plan and the revised graph |
| P1 | Migrate both literature packages into the data model (sections 4.4, 4.8) and run the quote pilot | Both projects validate; contradiction report reviewed; after the pilot Rino has reviewed the data model and decided the back-fill scope |
| P2 | Generators for xlsx and graph, with a round-trip test against the revised graph | Round-trip differences are explained |
| P3 | New HTML generator with the layout of section 4.7 | The layout acceptance of section 4.7 passes on both projects |
| P4 | pptx generator | Slides for both projects build from the dataset |
| P5 | Import, search, fetch and extraction for new works; recall test of D1 (section 4.10); a fresh literature project of Rino's as end-to-end test | A run on request adds verified works end to end; the recall test passes; Rino's fresh literature project runs from `init` to `build` |
| P6 | Optional: export to BibTeX or Zotero | — |

## 6. Infrastructure

The project runs on the OST ICE cluster in the standard layout `~/work/llm-literature-mapping/`:

| Path | Content | In Git |
| --- | --- | --- |
| `repo/` | This repository: code, tests, docs, maintained configuration | yes |
| `storage/` | Durable files: handed-over legacy packages in `inputs/` (read-only, except project A's graph, which is revised in place), one folder per literature project (D9) | no |
| `runtime/` | Python environment `venvs/native`, uv and its cache, logs, scratch, API response and parsed-text caches, `secrets/` for API keys | no |

### Environment and checks

- Python 3.12 in `../runtime/venvs/native`, built from `pyproject.toml` and `uv.lock` only inside Slurm with `scripts/provision_native.sh` (`--lock` after a dependency change).
- CI (`.github/workflows/quality.yml`) refuses PDF, xlsx, pptx, env and `secrets/` paths anywhere in the Git history (D8) and runs Ruff, mypy, basedpyright and compileall; pytest joins with the first tests.

### Literature APIs

Reachability probed from the ICE login node on 2026-12-08 and from a compute node on 2026-12-11 (job 948952); keys, limits and costs measured on 2026-12-08:

| Service | Result | Consequence |
| --- | --- | --- |
| OpenAlex | reachable; personal key active (1 USD per day) | Without a key, all users behind the same IP share 0.10 USD per day, and cursor paging stops after the first page (at most 10,000 results). Measured cost: lookup by DOI or ID free, filter page (up to 200 results) 0.0001 USD, search page 0.001 USD. PDFs from its content service cost about 0.01 USD each by its documentation (not measured) |
| Semantic Scholar | reachable; without a key a single lookup answered, snippet searches answered 429 | Not used unless the recall test of D1 shows gaps |
| Unpaywall | reachable | Not used: it runs on OpenAlex data since late 2025 and needs a contact address in every request |
| arXiv API and PDFs | reachable | No key needed |
| doi.org, Crossref | reachable | No key needed |

API keys live in `../runtime/secrets/api.env` (one `NAME=value` per line, for example `OPENALEX_API_KEY`; folder mode 700, file mode 600), are never versioned and never printed. Compute nodes reach PyPI and all services above, so search, fetch, parsing, builds and screenshot tests can run in Slurm; single lookups stay on the login node.

## 7. Open points

- Rino's acceptance of the revised graph of reference project A, including the overview captions, which the page places in the browser instead of precomputing them (section 4.11, P0).
- Data model and scope of the quote back-fill: decided by Rino on 2026-12-14 (every work and every kind of statement is checked automatically, wrong codes are corrected, several quotes per statement); the review step that does it is being designed (P1).
- General usability, which Rino left for a later discussion: details of operation such as command names, the prompts after `init` and the flow in `CLAUDE.md`, refined when P5 builds them and tested with Rino's fresh project.
- Topic and material of Rino's fresh test project (P5).
- PDFs without a usable text layer (scanned, or a garbled layer): their text is recovered with RapidOCR (Apache-2.0, runs on CPU, models bundled with the package) instead of Docling.
- A write lock per project folder for all writing steps, needed once several agents write to one project at the same time (deferred).
- Before the repository goes public: licence file, English README for colleagues, Claude's check of history and documentation; then Rino publishes it.

## 8. Working agreement

- Each step is agreed with Rino. Tasks, decisions and results are recorded in the local project views (`.project/`).
- Anything that overwrites or deletes, needs a force push or substantial compute time is asked first; Slurm use follows the ICE rules.
