# LLM Literature Mapping

**From a research question to a literature map you can check, quote by quote.** You work with an AI agent in a chat. It searches OpenAlex, fetches open-access PDFs, reads and classifies the works with you and files every statement with a quote. The code checks each quote verbatim in the PDF and marks what it cannot confirm as unverified.

![The whole literature network of a demo project: four guiding questions lead through method groups and building blocks to twelve papers, grouped into four topic clusters and linked by what builds on what](docs/images/network-overview.png)

## 📌 Overview

A build gives, by default:

- **Network page (HTML):** the interactive literature network, from guiding question to method to work.
- **Workbook (xlsx):** every work with its classification and statements.
- **Deck (pptx):** the literature overview, with detail slides for the works the agent writes slide texts for (by default the core works).
- **BibTeX (`.bib`):** for biber, BibTeX, Citavi and Zotero.

The project lists which of the network page, workbook and deck it wants; the `.bib` and a check report come with every build.

**Who does what.** The agent does the judgement: it talks the scope through with you, reads and classifies the works and picks the quotes. This is what uses your Claude plan. The code does the mechanics without a model call: it searches OpenAlex, downloads open-access PDFs, names every PDF and files it by topic, and builds the outputs.

Projects can be in English or German. The tool was developed and tested on German projects with Claude Code. Other agents with shell access can follow the skill's Markdown guide, but this is untested.

<table>
  <tr>
    <td width="50%"><img src="docs/images/network-paper.png" width="100%" alt="A selected paper with its direct neighbours, in the light theme"></td>
    <td width="50%"><img src="docs/images/network-quotes.png" width="100%" alt="The detail panel of a paper: every statement with its checked quote, page and place, one further passage unfolded"></td>
  </tr>
  <tr>
    <td>Select a paper and the map lights up the papers it builds on and the blocks it shows.</td>
    <td>Every statement with its quote, page and place, checked in the PDF.</td>
  </tr>
</table>

The pictures show a demo project with twelve open-access arXiv papers on diffusion models for image generation.

## ⚙️ Setup

You need Linux or WSL, Claude Code and, optionally, a free OpenAlex API key (without one, OpenAlex serves only the first page of each query). The workspace folder must lie on a local Linux file system; under WSL keep it inside the Linux file system (for example `~/literature`), not under `/mnt/c`. `init` and the commands that write into a project refuse network file systems such as NFS (`status` only reads). The agent reads every work it files, so a project uses noticeably more of your Claude plan or API credits than an ordinary chat; on a smaller plan a larger project may take several sessions. Everything filed is kept in `records/`, so a later session picks up from there.

Once, in the folder where you start every literature session:

```bash
mkdir ~/literature && cd ~/literature
claude plugin marketplace add Rinovative/llm-literature-mapping --scope project && claude plugin install literature-mapping@llm-literature-mapping --scope project
```

Then start `claude` in that folder. On first use the agent offers to install the command `llm-literature-mapping` and does so after your yes. `claude plugin update literature-mapping` brings a newer version later.

## 💬 Usage

Describe the topic and what you already have: an idea, an earlier conversation, a list of works or PDFs. The agent creates the project, asks at every choice with a recommendation, searches and files works, and builds the outputs. Messages could read:

```text
Start a new literature project on <topic>.
Start a project from this conversation: <path to an exported chat>.
Import the PDFs I put into <project>/inbox/.
Continue <project>: search for more work on <direction> and fetch the open-access PDFs.
Build the outputs.
Cut the .bib to the citations of my paper <paper>.aux.
```

<details>
<summary><strong>Show the workspace folders</strong></summary>

```text
~/literature/
├── .cache/            # API answers and page texts, shared by all projects
├── .secrets/api.env   # optional: OPENALEX_API_KEY=<your key>, never printed by the agent
└── <project>/         # one folder per literature project
    ├── outputs/       # what you open: network page, workbook, deck and .bib of each build
    ├── pdfs/          # the PDFs of the works, in a folder per topic cluster and sub-theme
    ├── inbox/         # your own PDFs, to be imported
    └── records/       # kept by the agent: settings, works, taxonomy, candidates, reports
```

</details>

## 📂 Repository Structure

- **Development:** [docs/development.md](docs/development.md)
- **ICE cluster at OST** (team-internal): [docs/ice.md](docs/ice.md)

<details>
<summary><strong>Show repository structure</strong></summary>

```text
.
├── .claude-plugin/
│   └── marketplace.json              # plugin marketplace of this repository
├── .github/workflows/
│   └── quality.yml                   # CI: history guard, lint, format, types, tests
├── docs/
│   ├── images/                       # pictures of this README
│   ├── development.md                # checkout, releases, dependencies, map layout
│   └── ice.md                        # the ICE cluster at OST (team-internal)
├── ice/
│   ├── AGENTS.md                     # rules for agents on the ICE cluster
│   └── provision_native.sh           # builds the Python environment in a Slurm job
├── llm_literature_mapping/           # the command `llm-literature-mapping`
│   ├── cli/                          # subcommands
│   ├── common/                       # paths, atomic writes, project locks
│   ├── evidence/                     # quote check, OCR, figure crops
│   ├── extraction/                   # PDF page texts
│   ├── layout/                       # map layout
│   ├── outputs/                      # network page, workbook, deck, .bib, status and build
│   ├── project/                      # data model, keys, candidates, store
│   ├── sources/                      # OpenAlex and Crossref, search, fetch, import
│   ├── __init__.py
│   └── __main__.py                   # `python -m llm_literature_mapping`
├── plugins/literature-mapping/       # the Claude Code plugin
│   ├── .claude-plugin/
│   │   └── plugin.json               # plugin manifest
│   └── skills/literature-mapping/
│       ├── sites/
│       │   └── ice.md                # site rules for the ICE cluster
│       ├── REFERENCE.md              # contracts: folders, commands, data model, quote check, outputs
│       └── SKILL.md                  # the agent's guide to the toolbox
├── scripts/                          # internal tool of the author
│   └── recall_test.py                # recall test of the search
├── tests/                            # unit and browser tests
├── .gitignore
├── AGENTS.md                         # rules for agents working on the code
├── LICENSE.md                        # MIT License
├── pyproject.toml                    # dependencies, entry point, tool settings
├── README.md
└── uv.lock                           # locked dependency versions
```

</details>

## 📄 License

This project is released under the [MIT License](LICENSE.md).
